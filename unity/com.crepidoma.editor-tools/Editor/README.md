# Editor

- Editor-only assembly `Crepidoma.EditorTools.Editor`; usage is in the [package README](../README.md).

## Contents

- `Crepidoma.EditorTools.Editor.asmdef` - the assembly; Addressables behind a version define.
- `AssemblyInfo.cs` - lets the tests see internals.
- `Arguments.cs` - the shared command line parser.
- `CommandRunner.cs` - results, exit codes, summary line and report.
- `ProjectPaths.cs` - paths relative to the project.
- `BuildCommand.cs` - player build.
- `BuildRequest.cs` - build inputs and summary line.
- `StampCommand.cs` - stamp inputs and command.
- `ExecutableStamp.cs` - writes the Windows version resource.
- `VersionInfoBlock.cs` - bytes of the version resource.
- `PeImage.cs` - refuses an executable that rewriting would damage.
- `CodeSigning.cs` - signtool lookup and run.
- `ShaderCheckCommand.cs` - shader compile check.
- `ShaderReport.cs` - shader issue lines and verdict.
- `ProfileDumpCommand.cs` - profiler recording to TSV.
- `MarkerAccumulator.cs` - self and total time per marker.
- `ReferenceScanCommand.cs` - scan of prefabs, scenes and data assets.
- `ReferenceScan.cs` - missing scripts and dangling references of objects.
- `AddressablesBuildCommand.cs` - Addressables content build.
- `ContentStamp.cs` - remembers what the content was built from.
- `RestoredFile.cs` - puts the settings asset back after a build with another profile.
