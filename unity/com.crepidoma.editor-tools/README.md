# Crepidoma Editor Tools

- Editor-only command line tools for any Unity 2022.3 or newer project. Nothing ships in a player.

## Install

Add one of these to the dependencies of the project's package manifest:

```json
"com.crepidoma.editor-tools": "https://github.com/Levia-Labs/Crepidoma.git?path=/unity/com.crepidoma.editor-tools"
```

```json
"com.crepidoma.editor-tools": "file:<path from Packages/ to this folder>"
```

To run the package's tests, also add `"testables": ["com.crepidoma.editor-tools"]`.

## Run

```sh
Unity -batchmode -quit -projectPath <project> -logFile - \
  -executeMethod Crepidoma.EditorTools.<Command>.Run <arguments>
```

- Arguments are `--name value`, `--name=value` (needed when the value starts with a dash) or `--flag`.
- Relative paths start at the project folder. An unknown argument fails.
- Each run ends with one `[crepidoma] <command> ok|failed: ...` log line.
- Exit code: 0 ok, 1 finding or failure, 2 usage. A check that looked at nothing fails.
- `--report FILE` writes the summary and every detail line.
- Unity reads some names itself, with one dash or two: `--version` would only print the editor version.

## Commands

| Command                      | Arguments                                                                                                              |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| **BuildCommand**             | `--target T --output PATH [--backend mono\|il2cpp] [--scene PATH]... [--define NAME]... [--development] [--stamp ...]` |
| **StampCommand**             | `--exe PATH --company N --product N [--product-version V] [--copyright TEXT]` and the signing arguments below          |
| **ShaderCheckCommand**       | `--folder Assets/X [--folder ...] [--keywords]`; needs a graphics device, so no `-nographics`                          |
| **ProfileDumpCommand**       | `--input FILE.raw --output FILE.tsv [--thread NAME]... [--min-ms N]`                                                   |
| **ReferenceScanCommand**     | `--folder Assets/X [--folder ...]`; read-only scan of serialized assets                                                |
| **AddressablesBuildCommand** | `[--profile NAME] [--clean] [--stamp FILE]`; needs `com.unity.addressables`                                            |

### Build

- Pass Unity's `-buildTarget` too: `--target` is a `BuildTarget` name and must be the active target.
- Without `--scene`, the enabled scenes of Build Settings are built.
- The backend set by `--backend` applies to this build only.
- With `--stamp` a Windows player is stamped; it takes the `StampCommand` arguments except `--exe`.

### Stamp and sign

- Windows editor only. `--product-version` defaults to the project's Player Settings version.
- Order: stamp, then sign. Rewriting resources breaks a signature, so a signed executable, or one
  with data after its last section, is refused before anything is written.
- The work happens on a temporary copy, which replaces the executable only when every step worked.
- Preferred: a certificate from the Windows certificate store, which needs no password:
  `--certificate-thumbprint SHA1 --timestamp-url URL`, plus `--certificate-machine-store` for the
  machine's store instead of the user's.
- With a certificate file: `--certificate FILE.pfx --certificate-password-env VARIABLE
--timestamp-url URL`. The password is read from the named variable and never logged, but
  `signtool` takes it as `/p`, so **it shows in the process list while signing runs**.
- The tool is found by `--signtool`, then `CREPIDOMA_SIGNTOOL`, then `PATH`, then the Windows SDK.

### Reference scan

- Reads prefabs, scenes, ScriptableObjects, other serialized assets and their sub-assets.
- The summary counts the files it did not read by extension. `.meta` import settings are never read.

### Addressables build

- A `--profile` choice lasts for this build only: the settings asset is put back byte for byte.
- With `--stamp` the settings asset must be saved as text. The saved active profile does not count, the
  profile in use does. Use one stamp file per project: the profiles share one output folder.

### Profile dump

- Frame lines: `F frame frameMs startMs`. Marker lines: `M frame thread marker selfMs totalMs calls`.

## Contents

- `package.json` - package manifest.
- `CHANGELOG.md` - what changed per package version.
- `LICENSE.md` - license reference.
- [`Editor/`](Editor/README.md) - the commands.
- [`Tests/`](Tests/README.md) - edit mode tests.
