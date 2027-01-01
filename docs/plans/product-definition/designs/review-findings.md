# Review findings, commit dd0c332fa, 2027-01-01 (reviewers' counts; verify before relying)

Paths under operator/ unless marked. overlay = hermes-smd-overlay. T = runners/tasks/tasks.
Other reports in this scratchpad: ../word-audit-rest.md, ../consolidation-rest.md, ../sprawl.txt, ../concepts.txt.

## Component map (non-test files/lines)

| Component      | Home today                                                                                                         | Name in code                                   | Homes       |
| -------------- | ------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------- | ----------- |
| Operator Agent | skills/ 300/61,781; overlay plugins; Hermes                                                                        | persona                                        | 2           |
| Gatekeeper     | overlay/webhook_gate.py, shared/gate_* 5/2,461; router, inbound, sender checks 16/5,075; sender enrollment 3/1,367 | gate, router, inbound (name used 0 times)      | 3           |
| Scheduler      | Hermes cron; cron code 6/1,605; seat queue; two crontabs                                                           | cron, queue                                    | 4           |
| Knowledge Base | workspace_broker/knowledge_for.py, rule_*; 3 plugins 15/6,623; spec_applier; runners/tasks; document_deliverables  | rule, spec, corrections, peer-memory           | 5           |
| Connectors     | connectors/ 197/43,768                                                                                             | -                                              | 4           |
| Broker         | workspace_broker/ 224/58,803                                                                                       | workspace broker                               | 1, overfull |
| Enforcer       | overlay/plugins/hermes-smd-trust 13/7,379                                                                          | trust, ceiling, exposure (name used 0 times)   | 5           |
| Recorder       | workspace_broker/audit_*, chain.py 3/750; overlay audit 13/5,543                                                   | audit                                          | 2 writers   |
| Caretaker      | five applier/installer folders + root_pollers 27/8,224; shared/heartbeat.py                                        | applier, poller, heartbeat (name used 0 times) | 2           |
| Coordinator    | document_deliverables/ 18/3,904; ops-machine/bin/ops-coordinator-_; broker handed_; runs/core                      | handed, finisher                               | 4           |
| Lead           | pages/lead.md, support/library_lead.py                                                                             | -                                              | 2           |
| Worker         | pages/worker.md, support/worker_cli.py                                                                             | -                                              | 2           |
| Checker        | pages/checker.md, support/check_agent.py, result_*                                                                 | verify, monitor                                | 2           |
| Supervisor     | supervisor.py, ops-supervisor                                                                                      | monitor                                        | 1           |
| Library        | 66/18,554                                                                                                          | stock, firm_standard                           | 7           |

## Findings

1. T has 95,243 lines; 86,154 reachable by import from document_deliverables/ and packs/. The seat's own command list is nine entries (seat_verbs.py). Document-making code lives in the seat's old package.
2. The Broker holds other components' work: rules (4,748 lines), chronology (4,249), drafting (4,821), request handover (2,409), the Record's writer, SMD's mailbox cleaner (2,401).
3. The Library is spread over broker, connector kit, Smokeball connector, spec_applier, establish_intake, runners/tasks, document_deliverables.
4. Enforcement scattered: beyond the trust plugin, eight plugins register ten more before-the-act checks (e.g. hermes-smd-reply/**init**.py:2505, hermes-smd-establishment/**init**.py:3688); others in seat_limit.py, recipient_policy.py, workspace_write.py:90.
5. Cost limits: document_deliverables/plumbing/cost.py:21 and support/handed_task.py:55 ($200), support/seat_task.py:69 ($30), worker_cli.py:91 ($50), stock_reader.py:93 ($3), packs/law_ca/negotiation/task.py:65 and negotiation_verbs.py:100 ($10); plus runs/core/spend.py, T/limits.py, T/budget.py, T/spend.py.
6. Broker does not hold every credential: templates/entrypoint.sh:373-397 (Microsoft settings with the gateway); connectors/smokeball/smokeball_connector/client.py:760-766 reads secrets from env.
7. overlay/webhook_gate.py (1,617 lines) does three components' jobs: checks incoming messages, sends the health report, clears the pause (:592, :631). Retired MCP dispatch at :755, :836, :921.
8. operator/README.md:24 teaches "10 product components" (Voice, Dashboard, Trust Ceiling). operator/CLAUDE.md teaches entitlements, exposure, trust ceilings.
9. Microsoft mail code three times: workspace_broker/msgraph_ops.py (950), overlay/shared/msgraph_client.py (730), connectors/msgraph-mail.
10. safety_substrate/refusal.py and trust_ceiling_log.py (871 lines) imported only by each other and tests; contracts/audit-action-type-producers.json names refusal.py as a writer.
11. Second Record writer without the chain: adapter/audit_log.py:599-671, used by bin/lib/evidence.py:88. Table described three times (overlay/shared/audit_contract.py:53, bin/lib/evidence.py:62, migrations/0001).
12. Pause has two readers: overlay/shared/cost_breaker.py:623 and connectors/_sdk/operator_connector_sdk/seat_stop.py:50; helper templates/skill_helpers.py:389 copied into nine skills.
13. adapter/ ships to the seat (templates/Dockerfile:664); live use found: decommission and evidence tools, price list read by document_deliverables/plumbing/cost.py.
14. Folders in no component: verticals/ (46 files), grading/ (42), assessment-eval/ (21), migrations/ (10, not applied).
15. Client settings: only ashton-price and ap-staging use `permissions:`; eight others and the three presets in customers/_template/presets/ use `entitlements:`/`exposure:`.

## Decisions by the Captain, 2027-01-01

- "a second identity is a second Operator": the persona layer is removed. Its contents become the Operator's own name/title, Style (tone), Handbook (skills), Permissions. Past Record entries and signed agreements keep the word. Hermes' own "profile" stays internal.
- Full licence to rewrite any part from scratch: "do not be precious with the code as written".
- Testing bar: a reliable employee, not perfection. Proof per piece is decided first and is short: the firm's real past requests end as they did, and nothing a client is allowed or refused changes. No invented edge cases, no test of the test.
- The firm (Ashton & Price) is unlikely to send work today or the next two days: the window for big lifts.
- Each restart of the firm's Operator needs the Captain's yes naming it. The firm's Operator is currently HELD on img-202701011613-f20fcaca.
