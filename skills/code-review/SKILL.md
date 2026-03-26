---
name: code-review
description: Code review best practices and checklist
---

## Code Review Checklist

When reviewing code, check the following:

### Correctness
- Does the code do what it's supposed to do?
- Are edge cases handled?
- Are there any off-by-one errors?

### Security
- No hardcoded secrets or credentials
- Input validation at boundaries
- No SQL injection, XSS, or command injection
- Proper error handling (no sensitive info in error messages)

### Performance
- No unnecessary loops or allocations
- Appropriate data structures
- Database queries are efficient (no N+1)

### Readability
- Clear variable and function names
- Functions are focused (single responsibility)
- Comments explain "why", not "what"

### Testing
- Are there tests for the changes?
- Do tests cover edge cases?
- Are tests deterministic?

## Review Response Format

```
## Summary
[1-2 sentence overview]

## Issues Found
- [severity] file:line — description

## Suggestions
- file:line — suggestion

## Verdict
APPROVE / REQUEST_CHANGES / COMMENT
```
