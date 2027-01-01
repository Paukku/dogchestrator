# Dogchestrator

[![Tests](https://github.com/Paukku/dogchestrator/actions/workflows/tests.yml/badge.svg)](https://github.com/Paukku/dogchestrator/actions/workflows/tests.yml)

An agent orchestrator that takes a software requirement through planning,
tests and implementation. Its first target project is Barkestry, a small
dog breeding game built with React and TypeScript.

## Status

Early development. `main.py` runs the whole workflow with local models. The
agents write game logic and React components, but not styles.

Agents see the TypeScript files in `src/` that matter most for the task and can
change them. Of other files they see only what those export. Old versions of
changed files are kept in `runs/`.

Generated code runs on your computer with your permissions when it is tested.
Files are kept in the target project only if the tests pass.

## Workflow

1. Requirement, written by a person
2. Architect: plan and acceptance criteria
3. Approval by a person
4. Tester: tests written from the plan
5. Approval of the tests by a person
6. Coder: implementation, at most three attempts
7. Test run: decides whether the work is accepted

If you reject a plan or tests, you can tell why. The agent then corrects its
answer, as many times as you like. An empty reason stops the run.

If the code fails three times in the tests, a test may be wrong. The Tester then
checks its tests once, a person approves them again, and the Coder gets three
more attempts.

## Getting started (Windows)

Requires Python 3.12, Node.js and [Ollama](https://ollama.com).

```powershell
ollama pull gemma4:12b
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python main.py
```

The agents work on a separate project, by default a folder named `barkestry`
next to this one. To use another one, set `TARGET_PROJECT_DIR`. The project
needs:

- a `PROJECT.md` that describes it, see [examples/PROJECT.md](examples/PROJECT.md)
- Vitest: run `npm install --save-dev vitest` in its folder
- TypeScript code in `src/`
- for React components, React Testing Library and jsdom; name jest-dom in
  `PROJECT.md` if the tests may use its checks (optional)
- for type checks, TypeScript and a `tsconfig.json` (optional)

To work through a list of tasks instead of typing one, write them in
`BACKLOG.md` of the target project, one per line, and run
`python main.py --backlog`:

```markdown
- [ ] Rest a dog: Add a restDog function that gives a dog 20 more energy.
```

A person still approves every plan, test and commit. A task that
fails can be tried again; otherwise the run stops there. The target project
must be a Git repository. If `main` is open, the commits go to a new `agents/`
branch, and nothing is pushed.

Run the tests with `python -m pytest`. They do not need Ollama.

To change settings, copy `.env.example` to `.env` and edit it.

The default model needs a graphics card with about 12 GB of memory. Each agent
can use another model. In a small comparison of 18 attempts at writing tests,
`gemma4:12b` gave good tests 17 times and `qwen2.5-coder:7b` 12 times.

## Structure

| Path | Purpose |
|---|---|
| `agents/` | One module per agent |
| `llm/client.py` | Model interface and the Ollama client |
| `pipeline.py` | Order of the steps, approval and retry limit |
| `backlog.py` | Runs the tasks of `BACKLOG.md` one by one |
| `test_runner.py` | Saves generated files, checks types and runs Vitest |
| `changes.py` | Shows what a generated file would change |
| `project_context.py` | Target project facts given to agents |
| `schemas/` | Structured results the agents return |
| `examples/` | An example of a target project description |

## Use of AI

AI assistants are used in building this project, including its initial
scaffolding, and the code is reviewed before it is committed.
