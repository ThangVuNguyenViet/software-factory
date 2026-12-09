# Routing

TLC reached 18 states and 24 steps. The chart draws 10 states and 12 arrows.
The view hides 8 steps, so the chart does not draw them.

## PlannedChildIsNeverRouted breaks
The shortest path has 1 step:
0. Planned child: new issue
1. the routing check closes it: Planned child: routed to a session

## SeparateIsNeverRouted breaks
The shortest path has 3 steps:
0. New issue
1. the routing check closes it: Routed to a session
2. the owner adds separate and reopens: Reopened, marked separate
3. the routing check closes it: Routed again

## Rules that hold
NoDeadlock
