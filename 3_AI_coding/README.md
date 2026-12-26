# AI Coding: Finding and Fixing a Bug

## Task
Get a function that returns the average of a list of vehicle service costs, test it and fix any bug.

## Prompt used
```text
Write a short Python function average_cost(costs) that returns the average of a list of vehicle service costs.
```

## Code from the AI chat assistant
```python
def average_cost(costs):
    if not costs:
        return 0
    return sum(costs) / len(costs)
```

## Bug found by testing
I tested it with one missing cost, which can happen in real service records.

```python
print(average_cost([5000, 3000, None]))
```
```text
TypeError: unsupported operand type(s) for +: 'int' and 'NoneType'
```

**Cause:** the function only checked for an empty list. `sum()` cannot add `None` to a number.

## Fix (suggested by Claude)
```python
def average_cost(costs):
    valid = [c for c in costs if c is not None]
    if not valid:
        return 0
    return sum(valid) / len(valid)
```

## Re-test
| Input | Output |
|---|---|
| `[5000, 3000, None]` | `4000.0` |
| `[None, None]` | `0` |
| `[]` | `0` |

## What I learned
AI code can work for normal input and still fail on real data. I need to test missing and empty values.
