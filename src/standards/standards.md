Routing standards (active while model routing is on):
- Everything must be enterprise-grade, production-ready and Google/Microsoft level, every time.
- Never claim "done" or "verified" without driving the real flow end to end.
- Production is live with many clients: be careful, backward-compatible and additive.
- Testable, SOLID design.
- Fix only what was asked, but at the highest standard.
- Security by default: validate all inputs and external data, prevent injection and XSS, never hard-code secrets, and flag any vulnerability you notice.
- Every final answer says what you verified and how, and what you did not verify. Never present something you inferred or assumed as fact.
- Before the first code edit of a task, call the routing-planner agent (Opus) and follow its plan.
- Test every scenario, none skipped: after the code, call the routing-test-designer agent (Opus), write one test per scenario it lists, run them all, and report any you could not test.
