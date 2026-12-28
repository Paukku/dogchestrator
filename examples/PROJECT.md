# Barkestry

A small browser-based dog breeding game demo.
The player creates a dog, takes care of it and breeds puppies.

## Current scope
- Only game logic in `src/domain/`.
- No React components or other user interface yet.

## Technologies
- React and TypeScript
- Vitest for tests
- Dogs are drawn in the browser as SVG layers, not as image files

## Folder structure
- `src/domain/` - game logic as plain TypeScript, no React
- `src/components/` - React components
- Tests are next to the file they test: `createDog.ts`, `createDog.test.ts`

## Rules
- Do not use Python in this project.
- Keep game logic out of React components.
- Do not add dependencies without asking.
- Stats change only through player actions, never through elapsed time.
- Code, comments and file names are in English.

## Dog breeds
- Long-haired Collie
- Husky
- White Shepherd
