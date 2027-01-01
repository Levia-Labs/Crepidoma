# Editor

- Edit mode tests of the pure logic and the command inputs.

## Contents

- `Crepidoma.EditorTools.Editor.Tests.asmdef` - the test assembly.
- `ArgumentsTests.cs` - command line parser.
- `ProjectPathsTests.cs` - path handling on two layouts.
- `BuildRequestTests.cs` - build inputs and summary.
- `ReportTests.cs` - verdicts, exit codes and missing arguments.
- `StampTests.cs` - version block, signing inputs, tool lookup, quoting.
- `ContentTests.cs` - marker times, content stamp, dangling reference.
- `ExecutableStampTests.cs` - refused and untouched executables.
- `SigningTests.cs` - password redaction and store certificates.
- `ProfileIsolationTests.cs` - file restore and the content fingerprint.
- `ReferenceScanTests.cs` - data assets, sub-assets and the skipped list.
- `Holder.cs` - data asset type of the scan tests.
