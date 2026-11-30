# Quill

Lightweight Sublime-style code editor (PyQt6 + QScintilla).

## Setup
    pip install -r requirements.txt
    python main.py

## Progress
- [x] Bit 1: Project setup and editor window
- [x] Bit 2: File menu (New, Open, Save, Save As, unsaved-changes prompt)
- [x] Bit 3: Tabs (multiple files, Ctrl+W to close)
- [x] Bit 4: Syntax highlighting, line numbers, bracket matching
- [x] Bit 5: Find & Replace (regex, case, whole word)
- [x] Bit 6: Sublime-style editing (Ctrl+D multi-cursor, duplicate/delete/move line, toggle comment)
- [x] Bit 7: Sidebar file tree (Open Folder, Ctrl+B) + fuzzy Go to File (Ctrl+P)
- [x] Bit 8: Command palette (Ctrl+Shift+P), JSON settings + themes, status bar, Go to Line (Ctrl+G),
      word wrap / whitespace / zoom, sort lines, trim whitespace, upper/lowercase, Set Syntax
- [x] Bit 9: Session restore (tabs, cursor, folder, window size), word auto-complete, reopen closed tab (Ctrl+Shift+T)
- [x] Bit 10: Find in Files (Ctrl+Shift+F) - background search, regex/case/word, click a result to jump to the match
- [x] Bit 11: Snippets - type a trigger + Tab (def, class, for, fn, log, html5 ...), Tab walks the stops, user snippets in JSON
- [x] Bit 12: Minimap - syntax-colored overview on the right, click/drag to scroll, View > Show Minimap
- [x] Auto bracket closing: ( [ { \" ' ` auto-pair, type-over, wrap selection, Backspace deletes pair, Enter between braces
- [x] Build system: F7 builds the current file, output panel, click/F4 to jump to errors, user build systems
- [x] Robustness: crash log (`~/.quill/crash.log` + error dialog), external-change detection (reload prompt, overwrite guard),
      single instance (later launches open files in the running window), drag-and-drop files onto the window, no console flash in a `--noconsole` exe
- [ ] Bit 13: ideas - split view, git status in sidebar, replace in files

## File tree
Right-click in the sidebar: New File / New Folder (use `sub/name.py` to create folders on the way), Rename (F2), Duplicate,
Delete (Del, permanent, asks first), Copy Path, Reveal in File Explorer. Open tabs follow renames and close on delete.

## Run with a folder
    python main.py path/to/project

## Settings & themes
Preferences > Open Settings (Ctrl+,) opens `~/.quill/settings.json`. Saving it applies
changes immediately. Keys: theme, font_family, font_size, tab_size, translate_tabs_to_spaces,
auto_close_brackets, indent_guides, word_wrap, show_whitespace, line_numbers, highlight_line, auto_indent, rulers (e.g. [80, 120]),
restore_session, auto_complete, auto_complete_threshold, minimap, minimap_width, single_instance.

Built-in themes: Dark, Monokai, Solarized Dark, Dracula. Add your own by dropping a JSON file in
`~/.quill/themes/` (any missing color falls back to Dark; optional `indent_guide` color; see themes.py for the keys).
Syntax colors are per category (comment, string, escape, number, keyword, type, builtin, class, function, decorator,
preprocessor, operator, variable, property, tag, attribute, regex, error, heading, bold, italic, link) under `"syntax"`.
Set QUILL_HOME to use a different config folder. (An existing `~/.sublime_lite` folder is still used if `~/.quill` doesn't exist yet.)

## Shortcuts
Ctrl+Shift+P palette | Ctrl+Shift+F find in files | Ctrl+P go to file | Ctrl+G go to line | Ctrl+B sidebar | Ctrl+, settings
Ctrl+= / Ctrl+- / Ctrl+0 zoom | Ctrl+D next occurrence | Ctrl+L select line | Ctrl+/ comment

## Build
F7 builds/runs the current file (Tools > Build) using the build system for its extension; output appears in
the BUILD RESULTS panel. Ctrl+Shift+B = Build With... (pick a system/variant), Ctrl+Pause = cancel,
F4 / Shift+F4 = next / previous error (or double-click an error line), Ctrl+Shift+F7 = show panel.
(Ctrl+B stays the sidebar toggle.) Built in: Python, Node.js, TypeScript, Bash, C, C++, Java, HTML.
Preferences > Open Build Systems (JSON) edits `~/.quill/build_systems.json`:
    [{"name": "Make", "selector": [".c"], "cmd": "make", "working_dir": "$project_path",
      "file_regex": "^(?P<file>.+?):(?P<line>\\d+)", "variants": [{"name": "Clean", "cmd": "make clean"}]}]
Variables: $file $file_path $file_name $file_base_name $file_extension $project_path $python.
Setting `save_before_build` (default true) saves modified files first.

## Snippets
Type a trigger (e.g. `def`, `for`, `log`, `html5`) and press Tab. Tab jumps between stops, Esc ends.
Syntax: `$1 $2` stops, `${1:default}` placeholder, `$0` final caret, `\t` indent, `\n` new line.
Preferences > Open Snippets (JSON) creates `~/.quill/snippets.json`:
    {"python": {"pr": "print($1)$0"}, "all": {"todo": "TODO: $0"}}
Saving the file reloads it. All snippets also appear in the command palette as "Snippet: <trigger>".

## Crashes, external changes, single instance, drag-and-drop
- **Crash log**: uncaught errors (including in worker threads and Qt callbacks) are appended to `~/.quill/crash.log`
  and shown in a dialog; hard crashes are written there too. The editor keeps running so you can save.
- **Changed on disk**: when the window regains focus or you switch tabs, a file modified by another program (git, a formatter...)
  offers to reload. Saving over a file that changed since you opened it asks first. A deleted file stays open, marked unsaved.
- **Single instance**: launching the editor again (double-click, `main.py file.py`) opens the files in the running window.
  Set `"single_instance": false` or pass `--new-instance` to get a separate window.
- **Drag and drop**: drop files or a folder onto the window, the tab bar or an editor to open them.

## Windows exe
Run `build_exe.bat` (needs Python + pip). It installs PyInstaller and produces `dist\Quill.exe` with the feather icon
(`quill.ico`) as the file/taskbar/window icon.
