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

## Go to Symbol and Ctrl+Tab
- **Ctrl+R** lists the functions, classes, methods and Markdown headings of the current file (nested ones are indented);
  type to filter, Enter to jump. It reads the file with a few regexes per language (Python, JS/TS, C-family, Java, C#, Go, Rust,
  Ruby, PHP, shell, Lua, SQL, CSS, Markdown, and a generic fallback), so no setup is needed.
- **Ctrl+Tab** shows your open tabs, most recently used first. Keep Ctrl held and press Tab (Shift+Tab goes back) to move;
  release Ctrl to switch. A quick tap flips between the last two tabs. Works across both split panes.

## Hot exit and crash recovery
Unsaved changes (and untitled tabs with text) are copied to `backups/` in the config folder a moment after you stop typing.
They are restored on the next start after a crash, a power cut, or a normal close. With `"hot_exit": true` (default) closing
the window never asks to save; set it to `false` to get the "Save changes?" prompts back (crash recovery still works).
A second window started with `--new-instance` does not use backups.

## Save options
Preferences menu / settings: `trim_trailing_whitespace` (skipped for Markdown), `ensure_final_newline`, and `auto_save`
(saves modified files when the window loses focus, but never overwrites a file changed by another program).

## Replace in Files (Ctrl+Shift+H) and Zen mode (Shift+F11)
- **Replace in Files**: search as in Find in Files (regex / case / whole word), type the replacement in the second box and press
  Replace All. Every match has a checkbox (tick a file to toggle all its matches); only ticked matches change. In regex mode
  `\1` / `\g<name>` work. Files keep their encoding, BOM and line endings. Open tabs without unsaved edits reload afterwards;
  a file that is open with unsaved changes, or that changed since the search, is skipped and listed. It cannot be undone, so it asks first.
- **Zen mode**: full screen with just the editor (menu, tabs, sidebar, panels and status bar hidden). Shortcuts still work.
  Shift+F11 again, View > Zen Mode or the palette brings everything back as it was.

## Local History
Every save keeps a snapshot (plus the on-disk version from before your first save). File > Local History... lists them, shows a
red/green diff of what restoring that version would change, and Restore replaces the tab's text as one undoable edit (Ctrl+Z
brings the current text back, Ctrl+S saves the restored one). Newest 60 per file, nothing older than 90 days, files over 2 MB skipped,
stored in `~/.quill/history/`. `"local_history": false` turns it off.

## Scratchpad (Ctrl+Alt+N)
A permanent note for pasted snippets and to-dos. Ctrl+Alt+N jumps to it (the cursor lands at the end), pressing it again returns to the
tab you came from. It saves itself a moment after you type, never asks to save, and is kept in `~/.quill/scratchpad.txt`.

## Quick calc (Ctrl+Alt+=)
Select `12*8+3` and press it: the selection becomes `99`. With nothing selected, the expression at the end of the line gets
` = result` appended (`rent 12*8+3` -> `rent 12*8+3 = 99`; an old `= value` is recomputed). Whole-number results also show
hex/binary in the status bar. Supports + - * / // % ** (`^` is power), & | << >> ~, parentheses, 0x1f / 0b101 / 1_000 / 1e3,
pi e tau, sqrt sin cos tan asin acos atan log ln exp abs round floor ceil min max. Parsed safely, never `eval`. Undoable.

## Recent files and folders
File > Open Recent lists the last folders and files you opened or saved (also in the command palette as "Open Recent: ...").
Stored in `recent.json` in the config folder; entries whose path is gone are dropped when clicked. Clear Recent empties the list.

## Line endings and encoding (status bar)
The status bar shows the file's line endings (LF / CRLF / CR, "(mixed)" if it had several) and its encoding. Both are clickable:
- **Line endings** - pick LF, CRLF or CR to convert the whole file (one undoable step, the tab becomes modified). New lines and
  pastes use the chosen style from then on.
- **Encoding** - *Reopen with Encoding* decodes the file on disk again (use it when accented characters look wrong; asks before
  discarding unsaved changes, and tells you if the file cannot be decoded that way). *Save with Encoding* saves the file in
  UTF-8, UTF-8 with BOM, UTF-16, Windows-1252 or Latin-1 (asks for a name first if the file is untitled).
Also in the command palette: "Line Endings: Convert to ...", "Encoding: Reopen with ...", "Encoding: Save with ...".

## Bracket tools
- **Ctrl+M** (Go > Jump to Matching Bracket) jumps to the partner of the ( [ { ) ] } next to the caret and stays on the same side
  of it (inside stays inside). Away from a bracket it jumps to the opening bracket of the enclosing pair.
- **Ctrl+Shift+M** (Edit > Select Inside Brackets) selects what is inside the enclosing pair. Press again to include the brackets,
  again for the next pair out. Brackets inside strings and comments are not paired with code ones.
- **Auto-close tags** (HTML and XML files, setting `auto_close_tags`, on by default): typing `>` after `<div class="x"` adds
  `</div>`; typing `</` completes the nearest unclosed tag; Enter between `<div>` and `</div>` opens an indented line.
  HTML void tags (`br`, `img`, `input` ...) and `<tag/>` are left alone, and nothing is added inside comments or `<script>` blocks.

## Bookmarks and jump back / forward
- **Bookmarks** (Go menu): **Ctrl+F2** toggles a bookmark on the current line, **F2** / **Shift+F2** jump to the next / previous one
  in the file (wrapping around), **Ctrl+Shift+F2** clears them. A blue marker and a soft line highlight show them; the gutter
  column only appears while the file has bookmarks. They move with their lines as you edit and are restored with the session
  (saved files only).
- **Alt+Left / Alt+Right** step back and forward through your cursor history. A location is remembered when the caret jumps 10 or
  more lines in one go (Go to Line, Go to Symbol, a search result, a bookmark, Ctrl+Home/End, a click far away) or when you switch
  tabs; ordinary typing and arrow-key movement are not recorded. Jumping somewhere new after going back drops the "forward" list.
  History covers both panes and skips tabs you have closed.
Also in the command palette: "Jump Back", "Jump Forward", "Toggle/Next/Previous Bookmark", "Clear Bookmarks".

## Startup and large files
- **Faster start**: the Find in Files and Build Results panels and the Go to File, Command Palette, Go to Symbol, Ctrl+Tab and Font
  dialogs are only loaded the first time you use them.
- **Large-file mode** switches on automatically when a file passes `large_file_lines` (default 100000) or `large_file_size_mb`
  (default 8) in settings.json. While it is on, code folding (including the lexer's fold computation), the minimap and the git
  change marks in the gutter are skipped, and the status bar shows "(large file)". It switches off again once the file is 10% under
  the limit, and the Fold commands tell you folding is off. Folding you turned off yourself stays off either way.
  Git change marks also stop above 5000 lines, as before, but now without first copying the whole file twice.

## Git
Needs `git` on your PATH. Works when the opened folder (or the current file) is inside a repository.
- Status bar shows the branch (`*` = uncommitted changes).
- Sidebar colors: yellow = modified, green = new/untracked, red = deleted, folders show if something inside changed.
- Gutter bars: green = added lines, amber = modified, red = deleted (compared with HEAD, updates as you type).
- Git menu / command palette: Commit (Ctrl+Alt+C), Stage/Unstage File, Stage All, Show Diff, Discard Changes,
  Checkout Branch, Pull (fast-forward only), Push, Refresh. Pull/Push never prompt for passwords: use a credential helper or SSH key.
- Turn it all off with `"git": false` in settings.

## Code folding
Click the arrows in the gutter, or use View: Fold (Ctrl+Shift+[), Unfold (Ctrl+Shift+]), Fold All (Ctrl+K, Ctrl+0),
Unfold All (Ctrl+K, Ctrl+J). Turn it off with View > Code Folding or `"code_folding": false`.

## Split panes
View > Split: Split Right (Alt+Shift+2), Split Down (Alt+Shift+8), Single Pane (Alt+Shift+1), Move Tab to Other Pane
(Ctrl+Alt+Right), focus pane 1/2 (Ctrl+1 / Ctrl+2). Each pane has its own tabs; a file lives in one pane at a time.
Closing the last tab of a pane collapses the split.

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

## Key bindings
Preferences > Open Key Bindings (JSON) opens `~/.quill/keybindings.json`; saving applies it immediately. Map a command name
(as shown in the menus / palette) to a shortcut, a list of shortcuts, or `null` to remove it:

    {"Duplicate Line": "Ctrl+Alt+D", "Go to Line": ["Ctrl+G", "Ctrl+Alt+G"], "Toggle Bookmark": null, "Fold All": "Ctrl+K, Ctrl+0"}

Unlisted commands keep their default. Preferences > Open Default Key Bindings shows every command name with its built-in
shortcut (reference only, regenerated each time). Unknown commands, unreadable shortcuts and clashes (two commands on one key,
or Ctrl+K vs the chord Ctrl+K, Ctrl+0) are reported when you save and never break startup.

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
  is reloaded silently if you have no unsaved edits in it (`"auto_reload": false` or Preferences to turn that off and get a prompt);
  if you do have unsaved edits it asks first. Saving over a file that changed since you opened it asks first. A deleted file stays open, marked unsaved.
- **Single instance**: launching the editor again (double-click, `main.py file.py`) opens the files in the running window.
  Set `"single_instance": false` or pass `--new-instance` to get a separate window.
- **Drag and drop**: drop files or a folder onto the window, the tab bar or an editor to open them.

## Windows exe
Run `build_exe.bat` (needs Python + pip). It installs PyInstaller and produces `dist\Quill.exe` with the feather icon
(`quill.ico`) as the file/taskbar/window icon.

## Windows installer and Explorer integration
- `build_installer.bat` builds the exe, then `Output\Quill-Setup.exe` with Inno Setup 6 or 7 (`installer.iss`). It installs per user by
  default (no admin prompt; "all users" is offered), adds Start menu / optional desktop shortcuts, and has two ticked-by-default tasks:
  - **Open with Quill** in the right-click menu of files, folders and folder backgrounds (folders open in the sidebar).
  - Quill in the **Open with** list for common text and code types (.txt .md .py .js .json .html ...).
  Everything is removed by the uninstaller. Windows picks the default app itself: use "Open with > Choose another app > Always" once.
- No installer needed: `Quill.exe --register-shell` / `--unregister-shell` (or `python main.py --register-shell`) writes/removes the
  same entries under HKCU, and the palette has "Windows: Add / Remove "Open with Quill" to Explorer Menu".
- Opening a file from Explorer hands it to the running window (single instance).
