import pytest
from backend.isa.mips32.assembler import MipsAssembler
from backend.isa.mips32.preprocessor import MipsPreprocessor

def test_macro_preprocessor():
    files = [{
        'filename': 'test.s',
        'content': '''
        %macro add_three(dst, src1, src2, src3)
            add dst, src1, src2
            add dst, dst, src3
        %end_macro
        
        main:
            add_three($t0, $t1, $t2, $t3)
        '''
    }]
    preprocessor = MipsPreprocessor()
    lines = preprocessor.preprocess(files)
    assert not preprocessor.errors
    texts = [l['text'].strip() for l in lines if l['text'].strip()]
    assert texts == ['main:', 'add $t0, $t1, $t2', 'add $t0, $t0, $t3']

def test_macro_assembler():
    assembler = MipsAssembler()
    files = [{
        'filename': 'main.s',
        'content': '''
        %macro push(reg)
            addi $sp, $sp, -4
            sw reg, 0($sp)
        %end_macro
        
        %macro pop(reg)
            lw reg, 0($sp)
            addi $sp, $sp, 4
        %end_macro
        
        main:
            li $t0, 5
            push($t0)
            pop($t1)
        '''
    }]
    res = assembler.assemble(files)
    assert not res['errors']
    assert len(res['machine_code']) == 5 # li expands to 1 (5 fits in 16-bit), push to 2, pop to 2.
    
    # Check that multi file extern/globl resolves fine.
    # main.s calls a function in lib.s
    multi_files = [
        {
            'filename': 'main.s',
            'content': '''
            .extern my_var
            .text
            .globl main
            main:
                la $t0, my_var
                lw $t1, 0($t0)
                jal my_func
            '''
        },
        {
            'filename': 'lib.s',
            'content': '''
            .data
            .globl my_var
            my_var: .word 42
            
            .text
            .globl my_func
            my_func:
                add $v0, $t1, $t1
                jr $ra
            '''
        }
    ]
    res_multi = assembler.assemble(multi_files)
    assert not res_multi['errors']
    assert len(res_multi['data_segment']) == 8 # 42 in a word, padded due to base addresses? wait, base is 0x10010000, 42 is one word, length=4 (wait, hex string is 8 chars).


def test_comments_after_macro_lines_are_not_part_of_them():
    pre = MipsPreprocessor()
    lines = pre.preprocess([{"filename": "main.s", "content": '''
    %macro inc(r)       # adds one to r
        addi r, r, 1
    %end_macro          # inc
    %macro done()
        syscall
    %end_macro
    inc($t0)  # bump (once)
    main: inc($t1)# bump
    inc $t2  # without parentheses
    done     # no arguments
    print("#", $t3)
    '''}])
    assert not pre.errors
    assert [l["text"].strip() for l in lines if l["text"].strip()] == [
        "addi $t0, $t0, 1", "main:", "addi $t1, $t1, 1", "addi $t2, $t2, 1", "syscall", 'print("#", $t3)']


@pytest.mark.parametrize("content, line, message", [
    ("nop\n%macro inc(r)\n addi r, r, 1\n%end_macro\ninc($t0, 5)", 5, "Macro 'inc' expects 1 argument, got 2"),
    ("nop\n%macro inc(r)\n addi r, r, 1\n", 2, "Unclosed macro definition for 'inc'"),
    ("%macro again()\n again()\n%end_macro\nnop\nagain()", 5, "Maximum macro recursion depth exceeded. (line 2, in the macro 'again')"),
    ("%macro twice()\n nop\n twice()\n twice()\n%end_macro\ntwice()", 6, "Maximum macro recursion depth exceeded. (line 3, in the macro 'twice')"),
    ("%macro big()\n" + "nop\n" * 1000 + "%end_macro\nnop\n" + "big()\n" * 60, 1054, "The macros of this program expand to more than 50000 lines"),
    ("%macro grow(a)\n grow(a a)\n%end_macro\ngrow($t0)", 4, "The arguments of macro 'grow' grow to more than 100000 characters (line 2, in the macro 'grow')"),
])
def test_macro_errors_have_their_line_and_file(content, line, message):
    errors = MipsAssembler().assemble([{"filename": "a.s", "content": "nop"}, {"filename": "b.s", "content": content}])["errors"]
    assert (errors[0]["file"], errors[0]["line"], errors[0]["message"]) == ("b.s", line, message)


def test_a_hash_in_a_quoted_macro_argument_is_not_a_comment():
    pre = MipsPreprocessor()
    lines = pre.preprocess([{"filename": "main.s", "content":
                             "%macro put(c)\n li $a0, c\n%end_macro\nput('#')  # a hash"}])
    assert [l["text"].strip() for l in lines if l["text"].strip()] == ["li $a0, '#'"]


# --------------------------------------------------------------------------- .eqv

def eqv_texts(content, filename="main.s"):
    pre = MipsPreprocessor()
    lines = pre.preprocess([{"filename": filename, "content": content}])
    return [l["text"].strip() for l in lines if l["text"].strip()], pre.errors


def test_eqv_substitutes_whole_identifiers_on_later_lines():
    texts, errors = eqv_texts('''
    .eqv SIZE 10
    .eqv A, 5
    .eqv ALIAS A        # one name may refer to another
    .eqv REG $t2
    .eqv ADDR arr+4
    .eqv SIZE 10        # the same value again is allowed
    msg: .asciiz "SIZE"
    li REG, SIZE        # SIZE in a comment stays
    li $t0, ALIAS
    lw $t1, ADDR($t3)
    li $t4, SIZES
    li $t5, 'A'
    ''')
    assert not errors
    assert texts == ['msg: .asciiz "SIZE"', 'li $t2, 10        # SIZE in a comment stays',
                     'li $t0, 5', 'lw $t1, arr+4($t3)', 'li $t4, SIZES', "li $t5, 'A'"]


def test_eqv_names_do_not_carry_into_the_next_file():
    pre = MipsPreprocessor()
    lines = pre.preprocess([{"filename": "a.s", "content": ".eqv N 3\nli $t0, N"},
                            {"filename": "b.s", "content": "li $t1, N"}])
    assert [l["text"] for l in lines if l["text"]] == ["li $t0, 3", "li $t1, N"]


@pytest.mark.parametrize("call, text", [
    (r'text("a\\b")', rb"a\b"), (r'text("a\0b")', b"a\0b"), (r'text("say \"hi\"")', b'say "hi"'),
    ('text("a, b (c)")', b"a, b (c)"), ("text ',', 1", None), ('text("")', b""),
])
def test_macro_arguments_are_put_in_as_written(call, text):
    result = MipsAssembler().assemble("%macro text(s)\n.asciiz s\n%end_macro\n.data\n" + call)
    if text is None:
        assert result["errors"][0]["message"] == "Macro 'text' expects 1 argument, got 2"
    else:
        assert not result["errors"] and bytes.fromhex(result["data_segment"]) == text + b"\0"


def test_a_macro_parameter_is_no_part_of_a_longer_name():
    lines = MipsPreprocessor().preprocess([{"content": "%macro m(a, n)\nli $a, n\nj .a\nj done.n\n%end_macro\nm(t0, 5)"}])
    assert [line["text"] for line in lines] == ["li $t0, 5", "j .a", "j done.n"]


def test_macro_arguments_may_have_the_names_of_parameters():
    lines = MipsPreprocessor().preprocess([{"content": "%macro two(x, y)\nadd $t0, x, y\n%end_macro\ntwo(y, x)"}])
    assert [line["text"] for line in lines] == ["add $t0, y, x"]


@pytest.mark.parametrize("content, line, message", [
    (".eqv X 1\n.eqv X 2", 2, '"X" is already defined'),
    (".eqv Y (Y)", 1, "Cannot substitute Y for itself in .eqv directive"),
    ("nop\n.eqv Z", 2, ".eqv needs a name and a value"),
    (".eqv add 5", 1, "'add' is an instruction, so it cannot be a name in .eqv"),
    (".eqv LI 5", 1, "'LI' is an instruction, so it cannot be a name in .eqv"),
    (".eqv c.eq.s, 5", 1, "'c.eq.s' is an instruction, so it cannot be a name in .eqv"),
    (".eqv .word 5", 1, "'.word' cannot be a name in .eqv: use letters, digits, _, . and $, and no register or directive"),
    (".eqv $T0 5", 1, "'$T0' cannot be a name in .eqv: use letters, digits, _, . and $, and no register or directive"),
    (".eqv 5 6", 1, "'5' cannot be a name in .eqv: use letters, digits, _, . and $, and no register or directive"),
    (".eqv A0 1\n" + "".join(f".eqv A{i} A{i - 1}+A{i - 1}\n" for i in range(1, 31)) + "li $t0, A30", 32,
     "The .eqv names on this line stand for more than 100000 characters"),
    (".eqv P Q\n.eqv Q P\nli $t0, P", 3, "The .eqv names on this line refer to each other without end"),
])
def test_eqv_errors_point_at_their_line(content, line, message):
    errors = MipsAssembler().assemble(content)["errors"]
    assert errors[0]["line"] == line and errors[0]["message"].startswith(message)


def test_eqv_program_assembles_and_runs():
    from backend.isa.mips32.machine import MipsSimulator
    r = MipsAssembler().assemble('''
    .eqv PRINT_INT 1
    .eqv EXIT 10
    .eqv COUNT 3
    .text
    main:
        li $a0, COUNT
        li $v0, PRINT_INT
        syscall
        li $v0, EXIT
        syscall
    ''')
    assert not r["errors"], r["errors"]
    sim = MipsSimulator()
    assert sim.load_program([m["hex"] for m in r["machine_code"]], r["data_segment"])
    state = sim.run()
    assert state["state"] == "finished" and state["output"] == "3"


# --------------------------------------------------------------------------- .macro

def assembled(source):
    """The words and the data of a program, or its errors as (line, message)."""
    built = MipsAssembler().assemble(source)
    return [(e["line"], e["message"]) for e in built["errors"]] or ([w["hex"][2:] for w in built["machine_code"]], built["data_segment"])


FOR = """.macro for (%i, %from, %to, %body)
        add   %i, $zero, %from
again:  %body ()
        add   %i, %i, 1
        ble   %i, %to, again
.end_macro
"""

# Programs and the words that MARS 4.5 makes of them
MARS_MACROS = {
    "parentheses and commas are optional": (
        ".macro add3 (%a,%b %c)\n add %a,%b,%c\n.end_macro\n.macro set %r %x\n li %r,%x\n.end_macro\nset $t1 2\nset ($t2,3)\nadd3($t0 $t1,$t2)",
        ["24090002", "240a0003", "012a4020"]),
    "parameters as in SPIM": (".macro p ($x)\n li $a0, $x\n.end_macro\np (5)", ["24040005"]),
    "no arguments": (".macro n\n nop\n.end_macro\nn()\nn ( )\nn", ["00000000"] * 3),
    "characters": (".macro a(%x)\n li $t0,%x\n.end_macro\na('a')\na(',')\na(' ')\na('\\n')", ["24080061", "2408002c", "24080020", "2408000a"]),
    "a name that begins like another": (".macro a(%a,%ab)\n li $t0,%ab\n li $t1,%a\n.end_macro\na(1,2)", ["24080002", "24090001"]),
    "labels are local": (".macro a\nx: b y\n b x\ny:\n.end_macro\na\na\nnop", ["04010001", "0401fffe", "04010001", "0401fffe", "00000000"]),
    "a label before a call": (".macro a(%x)\n li $t0,%x\n.end_macro\nx: a(1)\n b x", ["24080001", "0401fffe"]),
    "a label as an argument": (".macro m(%l)\n%l: j %l\n.end_macro\nm(here)", ["08100000"]),
    "a label outside": (".macro g\n b out\n.end_macro\ng\nnop\nout: nop", ["04010001", "00000000", "00000000"]),
    "one name, two macros": (".macro f(%x)\n li $t0,%x\n.end_macro\n.macro f(%x,%y)\n li $t0,%y\n.end_macro\nf(1)\nf(1,2)", ["24080001", "24080002"]),
    "the latest definition counts": (".macro a\n li $t0,1\n.end_macro\na\n.macro a\n li $t0,2\n.end_macro\na", ["24080001", "24080002"]),
    "a macro that a later one calls": (".macro o\n i\n.end_macro\n.macro i\n nop\n.end_macro\no", ["00000000"]),
    "a macro as an argument": (FOR + ".macro body\n syscall\n.end_macro\nfor ($t0,1,5,body)", ["20080001", "0000000c", "21080001", "2101ffff", "28210005", "1420fffb"]),
    "parts of an address": (".macro a(%o,%b)\n lw $t0,%o(%b)\n.end_macro\na(4,$sp)\na 8 $sp", ["8fa80004", "8fa80008"]),
    "a sign before a parameter": (".macro a(%x)\n addi $t0,$t0,-%x\n.end_macro\na(4)", ["2108fffc"]),
    "names of .eqv, before and after": (".eqv N 5\n.macro a(%x)\n li $t0,N\n li $t1,M\n li $t2,%x\n.end_macro\n.eqv M 6\na(M)", ["24080005", "24090006", "240a0006"]),
    "comments and strings": (".macro a(%x) # %z\n.data\n.asciiz \"%x %d\" # %q\n.text\n li $t0,%x\n.end_macro # d\na(1) # e", ["24080001"]),
    "capital letters": (".MACRO a\n nop\n.END_MACRO\na", ["00000000"]),
    "an unused macro with a mistake": (".macro a(%x)\n li $t0,%y\n nosuch\n.end_macro\nnop", ["00000000"]),
}


@pytest.mark.parametrize("name", MARS_MACROS)
def test_macros_give_the_words_of_mars(name):
    source, words = MARS_MACROS[name]
    assert assembled(".text\n" + source)[0] == words


def test_a_macro_may_hold_data_and_take_strings():
    source = '.macro say (%text)\n.data\ntext: .asciiz %text\n.text\n la $a0, text\n.end_macro\nsay ("a, b")\nsay ("# \\"c\\"")'
    words, data = assembled(source)
    assert bytes.fromhex(data) == b'a, b\0# "c"\0' and words == ["3c011001", "34240000", "3c011001", "34240005"]


def test_macros_of_loops_can_be_nested():
    source = FOR + """.macro cell
        mul $a0, $s0, $s1
        li $v0, 1
        syscall
.end_macro
.macro row
        for ($s1, 1, 3, cell)
.end_macro
main:   for ($s0, 1, 2, row)
        li $v0, 10
        syscall
"""
    from backend.isa.mips32.machine import MipsSimulator
    built = MipsAssembler().assemble(source)
    assert not built["errors"], built["errors"]
    sim = MipsSimulator()
    sim.load_program([w["hex"] for w in built["machine_code"]], built["data_segment"])
    assert sim.run()["output"] == "123246"
    assert set(built["address_map"].values()) == {15, 16, 17}       # the lines of the calls, where a breakpoint can be


@pytest.mark.parametrize("source, errors", [
    (".macro a(%x)\n nop\n.end_macro\na\na(1,2)", [(4, "Macro 'a' expects 1 argument, got 0"), (5, "Macro 'a' expects 1 argument, got 2")]),
    (".macro a\n nop\n.end_macro\n.macro a(%x,%y)\n nop\n.end_macro\na(1)", [(7, "Macro 'a' expects 0 or 2 arguments, got 1")]),
    ("a\n.macro a\n nop\n.end_macro", [(1, "The macro 'a' is used before its definition on line 2")]),
    (".macro li(%x)\n nop\n.end_macro", [(1, "'li' is an instruction, so it cannot be the name of a macro")]),
    (".macro\n nop\n.end_macro", [(1, ".macro needs a name, as in '.macro print_int (%x)'")]),
    (".macro 5\n nop\n.end_macro", [(1, "'5' cannot be the name of a macro: use letters, digits, _, . and $, and no register or directive")]),
    (".macro a(x)\n nop\n.end_macro", [(1, "'x' cannot be a parameter of a macro: its name has to start with %, as in %x")]),
    (".macro a($t0)\n nop\n.end_macro", [(1, "'$t0' cannot be a parameter of a macro: its name has to start with %, as in %x")]),
    (".macro a(%x,%x)\n nop\n.end_macro", [(1, "The macro 'a' has two parameters called '%x'")]),
    ("nop\n.end_macro", [(2, ".end_macro has no .macro before it")]),
    (".macro a\n nop\n.end_macro a\na", [(3, ".end_macro takes nothing after it, not 'a'")]),
    ("nop\n.macro a\n nop", [(2, "Unclosed macro definition for 'a'")]),
    (".macro a\n.macro b\n nop\n.end_macro\n.end_macro", [(2, "A macro cannot be defined inside another one, and 'a' has no .end_macro before this line")]),
    (".macro a(%x)\n li $t0,%y\n.end_macro\na(1)\na(2)", [(2, "The macro 'a' has no parameter '%y'")]),
    (".macro a\n nop\n a\n.end_macro\na", [(5, "Maximum macro recursion depth exceeded. (line 3, in the macro 'a')")]),
    (".macro a(%x)\n li $t0,%x\n nosuch $t0\n.end_macro\nnop\na(1)", [(6, "Unknown instruction: 'nosuch' (line 3, in the macro 'a')")]),
    (".macro a\n b nowhere\n.end_macro\na", [(4, "Undefined label: 'nowhere' (line 2, in the macro 'a')")]),
    ("%macro a(x)\n li $t0,x\n nosuch\n%end_macro\na(1)", [(5, "Unknown instruction: 'nosuch' (line 3, in the macro 'a')")]),
])
def test_mistakes_in_macros_have_a_message(source, errors):
    assert assembled(source) == errors


def test_each_file_has_its_own_macros():
    a = {"filename": "a.s", "content": ".macro one\n li $t0, 1\n.end_macro\none"}
    b = {"filename": "b.s", "content": "one"}
    errors = MipsAssembler().assemble([a, b])["errors"]
    assert [(e["file"], e["message"]) for e in errors] == [("b.s", "Unknown instruction: 'one'")]
    assert not MipsAssembler().assemble([a, {"filename": "b.s", "content": a["content"]}])["errors"]
    assert MipsAssembler().assemble([{"filename": "a.s", "content": ".macro one\n nop"}, b])["errors"][0]["message"] == "Unclosed macro definition for 'one'"


@pytest.mark.parametrize("source, words", [
    (".macro m(%base)\n la $t0, %base+4\n.end_macro\n.data\nz: .word 1,2\n.text\nm(z)", ["3c011001", "34280004"]),
    (".macro m\n.data\ntable: .word 1,2\n.text\n la $t0, table+4\n.end_macro\nm\nm", ["3c011001", "34280004", "3c011001", "3428000c"]),
])
def test_a_name_that_ends_in_e_is_no_number(source, words):
    assert assembled(source)[0] == words


def test_a_label_before_end_macro_is_the_macro_s():
    assert assembled(".macro m\n b done\n nop\ndone: .end_macro\nm\nnop\ndone: nop")[0] == ["04010001", "00000000", "00000000", "00000000"]


def test_both_kinds_of_macros_work_together():
    a = {"filename": "a.s", "content": ".macro one\n li $t0, 1\n.end_macro\n%macro two(x)\n one\n x\n%end_macro"}
    b = {"filename": "b.s", "content": ".macro one\n li $t0, 2\n.end_macro\n.macro three\n li $t0, 3\n.end_macro\ntwo(three)\none"}
    built = MipsAssembler().assemble([a, b])
    assert not built["errors"] and [w["hex"][2:] for w in built["machine_code"]] == ["24080001", "24080003", "24080002"]
    assert assembled("%macro inc(r)\n addi r,r,1\n%end_macro\n.macro m\nx: %inc($t0)\n inc($t0)\n.end_macro\nm")[0] == ["21080001"] * 2
    assert assembled("%macro inc(r)\n addi r,r,1\n%end_macro\n.macro m\n li $t0, %inc\n.end_macro\nm") == [
        (5, "The macro 'm' has no parameter '%inc'")]
