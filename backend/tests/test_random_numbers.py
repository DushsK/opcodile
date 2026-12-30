# backend/tests/test_random_numbers.py
"""Random numbers and the time: syscalls 30 and 40 to 44. The numbers are what MARS 4.5 prints."""
import json

import pytest

from backend import trace, tracer
from backend.machine import MachineBase
from backend.random_streams import NEW_SEEDS, RandomStreams
from backend.session import Session
from tools import traces


def draws(stream, service, count, **registers):
    """Instructions that draw from a stream and print each number."""
    show = "" if service in (41, 42) else "mov.d $f12, $f0\n" if service == 44 else "mov.s $f12, $f0\n"
    given = "".join(f"li ${name}, {value}\n" for name, value in registers.items())
    printed = {41: 1, 42: 1, 43: 2, 44: 3}[service]
    return f"li $a0, {stream}\n{given}li $v0, {service}\nsyscall\n{show}li $v0, {printed}\nsyscall\nli $a0, 32\nli $v0, 11\nsyscall\n" * count


def seeded(stream, seed):
    return f"li $a0, {stream}\nli $a1, {seed}\nli $v0, 40\nsyscall\n"


EXIT = "li $v0, 10\nsyscall\n"


def session_with(source, **more):
    session = Session()
    built = session.request("assemble", {"assembly": ".text\nmain:\n" + source})[1]
    assert not built["errors"], built["errors"]
    return session, lambda **changed: session.request("load", {**built, **more, **changed})


def finished(session):
    status, state = session.request("step", {"count": 5000})
    assert (status, state["state"]) == (200, "finished"), state["error"]
    return state


@pytest.mark.parametrize("service, registers, printed", [
    (41, {}, "-1170105035 234785527 -1360544799 "),
    (42, {"a1": 100}, "30 63 48 "),
    (43, {}, "0.7275637 0.054665208 0.6832234 "),
    (44, {}, "0.7275636800328681 0.6832234717598454 0.30871945533265976 "),
])
def test_a_seed_gives_the_numbers_of_mars(service, registers, printed):
    session, load = session_with(seeded(3, 42) + draws(3, service, 3, **registers) + EXIT)
    load()
    state = finished(session)
    assert state["output"] == printed and "random_seed" not in state


def test_streams_do_not_disturb_each_other():
    one, other = RandomStreams(), RandomStreams()
    one.start(0, 42), one.start(9, 42), other.start(0, 42)
    mixed = [one.word(stream) for stream in (0, 9, 0, 9)]
    alone = [other.word(0), other.word(0)]
    assert mixed[::2] == mixed[1::2] == alone


def test_numbers_below_a_bound_fill_the_whole_range():
    streams = RandomStreams(5)
    for bound in (1, 2, 3, 10, 64, (1 << 30) + 1, (1 << 31) - 1):
        drawn = [streams.below(0, bound) for _ in range(400)]
        assert 0 <= min(drawn) and max(drawn) < bound
        assert bound > 10 or set(drawn) == set(range(bound))


@pytest.mark.parametrize("bound", [0, -1])
def test_a_bound_that_is_not_positive_is_an_error(bound):
    session, load = session_with(draws(0, 42, 1, a1=bound))
    load()
    state = session.request("step", {"count": 100})[1]
    assert state["error"] == "Runtime exception at 0x0040000c: Upper bound of range cannot be negative (syscall 42)"
    assert state["cp0"]["cause"] >> 2 & 31 == 8 and "random_seed" not in state


def test_without_a_seed_each_load_gives_other_numbers_and_says_how_to_get_them_again(monkeypatch):
    chosen = iter([111, 222])
    monkeypatch.setattr("backend.random_streams.random.randrange", lambda below: next(chosen) if below == NEW_SEEDS else None)
    session, load = session_with(draws(0, 41, 2) + draws(1, 42, 2, a1=1000) + EXIT)
    states = []
    for seed in (None, None, 111, 222):
        assert load(seed=seed)[0] == 200
        assert "random_seed" not in session.request("state")[1]
        states.append(finished(session))
    assert [s["random_seed"] for s in states] == [111, 222, 111, 222]
    outputs = [s["output"] for s in states]
    assert outputs[:2] == outputs[2:] and outputs[0] != outputs[1]


def test_the_seed_of_the_run_is_for_stream_0_what_the_program_would_give_it():
    session, load = session_with(draws(0, 41, 1) + EXIT, seed=42)
    load()
    assert finished(session)["output"] == "-1170105035 "
    session, load = session_with(draws(0, 41, 1) + draws(1, 41, 1) + EXIT, seed=42)
    load()
    first, second = finished(session)["output"].split()
    assert first == "-1170105035" != second


@pytest.mark.parametrize("seed", ["7", 1.5, True, 1 << 31, -(1 << 31) - 1])
def test_a_seed_that_is_no_32_bit_number_is_refused(seed):
    session, load = session_with(EXIT)
    assert load(seed=5)[0] == 200
    status, body = load(seed=seed)
    assert (status, body["error"]) == (400, "'seed' must be a whole number from -2147483648 to 2147483647, or null.")
    assert session.simulator.seed == 5


def test_a_load_that_fails_leaves_the_seed_as_it_was():
    session, load = session_with(EXIT)
    load(seed=5)
    assert load(seed=6, data_segment="zz")[0] == 400
    assert session.simulator.seed == 5
    load()
    assert session.simulator.seed is None


@pytest.mark.parametrize("source", [
    seeded(0, 42) + draws(0, 41, 2) + seeded(0, 7) + draws(0, 41, 1) + EXIT,
    draws(0, 42, 2, a1=1500000000) + draws(-4, 44, 1) + draws(0, 43, 1) + EXIT,
])
def test_stepping_back_takes_back_the_draws(source):
    session, load = session_with(source)
    load()
    sim = session.simulator

    def shape():
        state = sim.get_state()
        return state["registers"], state["fpu"], state["output"], state.get("random_seed"), dict(sim.random._states)

    seen = []
    while sim.state != "finished":
        seen.append(shape())
        sim.step()
    end = shape()
    for before in reversed(seen):
        sim.step_backward()
        assert shape() == before
    sim.step(5000)
    assert shape() == end


def test_the_time_is_in_two_words():
    session, load = session_with("li $v0, 30\nsyscall\n" + EXIT)
    load()
    before = MachineBase.clock()
    registers = finished(session)["registers"]
    assert before <= registers[5] << 32 | registers[4] <= MachineBase.clock()
    session.simulator.clock = lambda: 0x123_89ABCDEF
    load()
    registers = finished(session)["registers"]
    assert (registers[4], registers[5]) == (0x89ABCDEF, 0x123)


def test_a_trace_says_what_the_program_got_from_outside():
    source = ".text\nmain:\n" + draws(0, 41, 1) + "li $v0, 30\nsyscall\nli $v0, 30\nsyscall\n" + EXIT

    def run(**given):
        lines = [json.loads(line) for line in tracer.run(tracer.load(source, **given))]
        for line in lines:
            trace.validate(line)
        looks = [dict(line["gpr"])[4] for line in lines[1:-1] if len(line.get("gpr", ())) == 2]
        return lines[0], looks, lines

    header, looks, lines = run()
    assert "seed" not in header and "time" not in header and looks == ["0x00000000", "0x00000001"]
    assert run()[2] == lines
    header, looks, others = run(seed=-9, time=1000)
    assert (header["seed"], header["time"], looks) == (-9, 1000, ["0x000003e8", "0x000003e9"])
    assert others[3]["gpr"] != lines[3]["gpr"]           # the number drawn


@pytest.mark.parametrize("key, value", [("seed", 0), ("seed", "1"), ("seed", 1 << 31), ("time", 0), ("time", -1), ("time", True)])
def test_a_header_with_a_wrong_seed_or_time_is_no_trace(key, value):
    header = tracer.header(tracer.load(".text\nmain: nop"))
    trace.validate(header)
    with pytest.raises(trace.TraceError, match=f"header.{key}: expected a number from"):
        trace.validate({**header, key: value})


def test_the_trace_tool_takes_a_seed_and_a_time(tmp_path, capsys):
    program = tmp_path / "draw.asm"
    program.write_text(".text\nmain:\n" + draws(0, 41, 1) + EXIT, encoding="utf-8")
    assert traces.main(["run", str(program), "--seed", "42", "--time", "5"]) == 0
    lines = capsys.readouterr().out.splitlines()
    header = json.loads(lines[0])
    assert (header["seed"], header["time"]) == (42, 5) and any('"out":"-1170105035"' in line for line in lines)
    assert traces.main(["run", str(program), "--time", "-1"]) == 2
    assert "header.time" in capsys.readouterr().err
