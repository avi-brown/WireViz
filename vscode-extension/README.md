# WireViz Layout Editor (VS Code)

Opens a WireViz harness YAML in the drag-and-drop layout editor (`wireviz --edit`) inside a VS Code tab.

## Use

1. Open a harness `.yml` file.
2. Click the circuit-board button in the editor title bar. A tab with the editor opens.
3. Drag blocks. Click Save (or Ctrl+S in the tab). Positions are written to `<name>.layout.yml` and the outputs are rebuilt.
4. Close the tab to stop the editor server.

The play button next to it builds the outputs without the editor.
Both commands are also in the Command Palette ("WireViz: ...") and in the Explorer context menu.

## Settings

- `wirevizLayout.command`: WireViz command. Empty: the nearest `wireviz.sh` in the YAML folder or a parent folder, else `wireviz` on PATH.
- `wirevizLayout.afterBuild`: shell command run in the YAML folder after each build and each Save, for example `python3 ../stripe_wires.py {stem}.svg`.

Output and errors: View > Output > "WireViz".

## Build and install

    python3 package.py
    code --install-extension wireviz-layout-0.1.0.vsix

Requires the WireViz fork with `--edit`, `--no-browser`, `--port` and `--after-build` (branch `my-features`).
