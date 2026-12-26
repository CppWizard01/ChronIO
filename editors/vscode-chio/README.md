# ChronIO (`.chio`) Syntax Highlighting

VS Code / Antigravity TextMate grammar and language configuration for `.chio` assembly files.

## Activate
Copy this folder into your editor's extensions directory as `chronio.chio-lang-0.1.0`:
- VS Code: `%USERPROFILE%\.vscode\extensions\chronio.chio-lang-0.1.0`
- Antigravity: `%USERPROFILE%\.antigravity\extensions\chronio.chio-lang-0.1.0` (and `.antigravity-ide\extensions\`)

Then press `Ctrl+Shift+P` and run **`Developer: Reload Window`**.

## Included
- Comments (`//`, with `;` also supported; `Ctrl+/` toggles `//`)
- Labels (`tx_loop:`)
- Directives (`.const`, `.lane`, `.pincfg`, `.lccfg`, `.linecode`)
- Instructions, control flow, and dot modifiers (`.ser`, `.autopush`, `.at`, `.sync`, …)
- SFRs (`SERDIV`, `LCCFG`, `TPER`, `TCMP`, …), GPRs (`R0`–`R7`, `X`, `Y`), constants, numbers, `[delay]` brackets, and `side`
- Auto-closing `{}`, `[]`, `()` and `repeat { ... }` indentation rules
