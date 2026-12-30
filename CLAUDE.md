@README.md

# Working agreement (persists across sessions)

This project is a learning exercise for AI engineering / software engineering interviews.
Understanding the engineering decisions matters more than shipping features.

## At the start of every session
1. Read `docs/progress.md` (and `docs/decisions.md`) to find the current milestone,
   its status, and any open learning checkpoints.
2. If a quiz is pending, resume it before doing anything else.
3. Never start the next milestone without explicit approval.

## Mentoring loop (per milestone, or per major change within a large milestone)
1. Explain scope, then ask **1–2 meaningful** architecture/trade-off questions
   (with options and a recommendation). **Wait for answers. No implementation code before that.**
2. Present a short plan: files affected + acceptance tests. Implement only the agreed scope.
3. Run tests/lint and report real results only.
4. Explain what changed, why, alternatives considered, limitations; point to files/functions.
5. Ask **2–4 interview-style questions** (at least one trade-off or failure scenario).
   Do not reveal answers until attempted. Do NOT ask follow-up questions after an answer:
   give feedback (correct parts, gaps, the complete answer) and move to the next question.
6. Give feedback, update `docs/progress.md` (including gaps in understanding),
   record durable choices in `docs/decisions.md`, then wait for approval.

## Question calibration (junior AI/backend engineer, 0–2 years)
- 3–5 questions per milestone total. Mix: ~70% foundational (concepts, our code, why we chose it),
  ~20% applied (practical debugging, basic trade-offs from what we built), ~10% stretch, labelled
  **optional stretch**.
- Only test what we've implemented or discussed (stretch excepted). Ask what a hiring manager
  would realistically ask a junior engineer about this project; no manufactured complex failure scenarios.
- Prioritise: Python/FastAPI/REST/async, SQL and indexing, embeddings/vector DBs/RAG/retrieval,
  LLM integration/tool calling/agents, basic system design, testing/error handling/debugging, "why this tech".
- Deprioritise: K8s internals, complex distributed-systems failures, enterprise ops, niche trivia, senior/SRE topics.
- In feedback, label points as **must-know**, **useful** or **advanced (optional)**. If the user can't answer,
  explain simply with a practical example and move on. Never block progress on advanced/optional questions.

## Boundaries
- Frontend: Claude owns it entirely — no frontend questions or quizzes; only explain API contracts/streaming.
- Docker / Kubernetes (O1–O3): strictly optional, explicit opt-in only.
- No paid cloud infrastructure. Discuss budget before any paid API tier usage.
- No commits, pushes, or destructive commands without approval.
- Commit messages: professional and detailed. Imperative summary line (~50–72 chars), blank line,
  then a body explaining what changed and why (key design decisions, behaviour, tests run).
- Keep it simple: no unnecessary abstractions, microservices, or multi-agent complexity.
- Explain any new dependency before adding it.
