# A random number below 0 with no handler: exception 8.
        .text
        .globl main
main:   li    $a0, 0
        li    $a1, 0
        li    $v0, 42
        syscall
