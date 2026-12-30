# Random numbers from streams with a seed: the services 40 to 44.
        .text
        .globl main
main:   li    $s1, 0                # stream 0, from the seed 42
        li    $a1, 42
        jal   seed
        li    $s0, 41               # any integer
        li    $s2, 4
        jal   draw
        li    $s0, 42               # below 100, below a power of 2, and below a bound
        li    $a1, 100              # for which many numbers have to be drawn again
        li    $s2, 8
        jal   draw
        li    $a1, 64
        jal   draw
        li    $a1, 1500000000
        jal   draw
        li    $a1, 1
        li    $s2, 1
        jal   draw
        li    $s1, -7               # another stream, from a negative seed
        li    $a1, -1
        jal   seed
        li    $s0, 41
        li    $s2, 3
        jal   draw
        li    $s1, 0                # the first one goes on where it was
        jal   draw
        li    $a1, 42               # and begins again
        jal   seed
        li    $s0, 41
        jal   draw
        li    $s2, 4                # singles and doubles
nextf:  li    $a0, 0
        li    $v0, 43
        syscall
        mov.s $f12, $f0
        li    $v0, 2
        syscall
        jal   line
        li    $a0, 0
        li    $v0, 44
        syscall
        mov.d $f12, $f0
        li    $v0, 3
        syscall
        jal   line
        addiu $s2, $s2, -1
        bnez  $s2, nextf
        li    $v0, 10
        syscall

seed:   move  $a0, $s1              # starts the stream $s1 from the seed $a1
        li    $v0, 40
        syscall
        jr    $ra

draw:   move  $t0, $s2              # prints $s2 numbers of the service $s0 from the stream $s1
nextd:  move  $a0, $s1
        move  $v0, $s0
        syscall
        li    $v0, 1
        syscall
        li    $a0, 32
        li    $v0, 11
        syscall
        addiu $t0, $t0, -1
        bnez  $t0, nextd
line:   li    $a0, 10
        li    $v0, 11
        syscall
        jr    $ra
