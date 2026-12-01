# Git Workflow

## Branches

- main: stable integration branch
- feature/infra: R1
- feature/monitoring: R2
- feature/network: R3
- feature/engine: R4

## Rules

1. Never push directly to main after initialization.
2. Work on the branch assigned to your role.
3. Synchronize regularly with origin/main.
4. Use clear and descriptive commit messages.
5. Open a Pull Request targeting main.
6. Wait for maintainer review before merging.
7. Respect the shared technical contract.
8. Never commit credentials or secrets.

## Commit conventions

- feat: new feature
- fix: bug fix
- docs: documentation
- test: tests
- refactor: code restructuring
- chore: maintenance
- ci: CI/CD changes
