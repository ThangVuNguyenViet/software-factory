# Routing

TLC reached 20 states and 28 steps. The chart draws 12 states and 16 arrows.
The view hides 8 steps, so the chart does not draw them.

## PlannedChildIsNeverRouted breaks
The shortest path has 1 step:
0. Planned child: new issue
1. the fold check closes it: Planned child: folded into a task

## SeparateIsNeverRouted breaks
The shortest path has 3 steps:
0. New issue
1. the fold check closes it: Folded into a task
2. the owner adds separate and reopens: Reopened, marked separate
3. the routing check closes it: Routed again

## Rules that hold
NoDeadlock
