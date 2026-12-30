#! mars: draws other numbers in each run, and shows the time of the day
# What a program gets from outside: numbers of streams without a seed of its own, and the time.
        .text
        .globl main
main:   li    $s1, 0
        jal   draw                  # stream 0 starts from the seed of the run itself
        jal   draw
        li    $s1, 1                # the others from seeds of their own that depend on it
        jal   draw
        li    $s1, -1
        jal   draw
        li    $a0, 5                # the seed of a program goes first
        li    $a1, 42
        li    $v0, 40
        syscall
        li    $s1, 5
        jal   draw
        li    $v0, 30               # the clock goes on by one at each look
        syscall
        move  $s2, $a0
        li    $v0, 30
        syscall
        subu  $a0, $a0, $s2
        li    $v0, 1
        syscall
        move  $a0, $a1
        syscall
        li    $v0, 10
        syscall

draw:   move  $a0, $s1
        li    $v0, 41
        syscall
        li    $v0, 1
        syscall
        li    $a0, 10
        li    $v0, 11
        syscall
        jr    $ra
