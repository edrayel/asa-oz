"""Small, dependency-free games for the Asa-OZ™ members' lounge."""

import random


def _pattern(row, col):
    return (3 * (row % 3) + row // 3 + col) % 9


def _shuffled(items, rng):
    items = list(items)
    rng.shuffle(items)
    return items


def generate_sudoku(seed, clues=36):
    """Return (puzzle, solution) as 81-character strings, 0 for blank."""
    rng = random.Random(seed)

    rows = [band * 3 + r for band in _shuffled(range(3), rng) for r in _shuffled(range(3), rng)]
    cols = [stack * 3 + c for stack in _shuffled(range(3), rng) for c in _shuffled(range(3), rng)]
    nums = _shuffled(range(1, 10), rng)

    solution = [[0] * 9 for _ in range(9)]
    for i in range(9):
        for j in range(9):
            solution[rows[i]][cols[j]] = nums[_pattern(i, j)]
    puzzle = [row[:] for row in solution]

    cells = [(r, c) for r in range(9) for c in range(9)]
    rng.shuffle(cells)
    removed = 0
    target = max(20, 81 - int(clues))
    for r, c in cells:
        if removed >= target:
            break
        puzzle[r][c] = 0
        removed += 1

    flat_puzzle = "".join(str(v) for row in puzzle for v in row)
    flat_solution = "".join(str(v) for row in solution for v in row)
    return flat_puzzle, flat_solution


def score_for(seconds, mistakes):
    """Higher is better. Fast, clean solves score highest."""
    seconds = max(0, int(seconds or 0))
    mistakes = max(0, int(mistakes or 0))
    return max(100, 1200 - seconds * 2 - mistakes * 75)