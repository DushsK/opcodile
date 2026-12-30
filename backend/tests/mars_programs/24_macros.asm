# Macros: a multiplication table and a sorted list, written with .macro
        .eqv  SIZE 6

.macro print_int (%x)
        move  $a0, %x
        li    $v0, 1
        syscall
.end_macro

.macro print_str (%text)
        .data
text:   .asciiz %text
        .text
        la    $a0, text
        li    $v0, 4
        syscall
.end_macro

.macro push (%r)
        addiu $sp, $sp, -4
        sw    %r, 0($sp)
.end_macro

.macro pop (%r)
        lw    %r, 0($sp)
        addiu $sp, $sp, 4
.end_macro

.macro for (%i, %from, %to, %body)
        li    %i, %from
again:  %body ()
        addi  %i, %i, 1
        ble   %i, %to, again
.end_macro

.macro cell
        mul   $t2, $s0, $s1
        print_int ($t2)
        print_str ("\t")
.end_macro

# Swaps two words of the list if they are out of order
.macro order (%at, %next)
        lw    $t0, %at($s2)
        lw    $t1, %next($s2)
        ble   $t0, $t1, done
        sw    $t1, %at($s2)
        sw    $t0, %next($s2)
done:
.end_macro

.macro order (%a %b %c)
        order (%a, %b)
        order (%b, %c)
.end_macro

        .data
list:   .word 31, 4, 15, 9, 26, 5

        .text
        .globl main
main:   li    $s0, 1
row:    for ($s1, 1, 4, cell)
        print_str ("\n")
        addi  $s0, $s0, 1
        ble   $s0, 3, row

        la    $s2, list
        li    $s3, SIZE
sort:   order 0 4 8
        order 8 12 16
        order 16 20
        addi  $s3, $s3, -1
        bgtz  $s3, sort

        li    $s3, 0
show:   sll   $t3, $s3, 2
        addu  $t3, $t3, $s2
        lw    $s4, ($t3)
        push  $s3
        li    $s3, 99
        print_int $s4
        print_str (", ")
        pop   $s3
        addi  $s3, $s3, 1
        blt   $s3, SIZE, show
        li    $v0, 10
        syscall
