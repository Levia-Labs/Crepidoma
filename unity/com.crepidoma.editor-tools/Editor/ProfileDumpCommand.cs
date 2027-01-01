using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor.Profiling;
using UnityEditorInternal;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// A profiler recording as tab-separated lines:
    /// <c>-executeMethod Crepidoma.EditorTools.ProfileDumpCommand.Run --input FILE.raw
    /// --output FILE.tsv [--thread NAME ...] [--min-ms N] [--report FILE]</c>.
    /// A frame line is <c>F frame frameMs startMs</c>, a marker line
    /// <c>M frame thread marker selfMs totalMs calls</c>. Markers under <c>--min-ms</c> in a frame
    /// (default 0) are left out.
    /// </summary>
    public static class ProfileDumpCommand
    {
        // The names Unity gives its two frame threads.
        private static readonly string[] DefaultThreads = { "Main Thread", "Render Thread" };

        public static void Run() => CommandRunner.Run("profile", Execute);

        public static CommandResult Execute(string[] commandLine)
        {
            Arguments arguments = Arguments.Parse(
                commandLine,
                new[] { "input", "output", "thread", "min-ms", "report" },
                Array.Empty<string>()
            );
            string input = ProjectPaths.ExistingFile(arguments, "input");
            string output = ProjectPaths.Resolve(ProjectPaths.Root, arguments.Required("output"));
            float minMs = arguments.Number("min-ms", 0f);
            var threads = new HashSet<string>(
                arguments.Has("thread") ? arguments.All("thread") : DefaultThreads,
                StringComparer.Ordinal
            );

            if (!ProfilerDriver.LoadProfile(input, false))
                throw new IOException($"the profiler cannot load {input}");

            Directory.CreateDirectory(Path.GetDirectoryName(output));
            int frames = 0;
            int markers = 0;

            using (var writer = new StreamWriter(output, false, new UTF8Encoding(false)))
            {
                writer.NewLine = "\n";

                for (
                    int frame = Math.Max(0, ProfilerDriver.firstFrameIndex);
                    frame <= ProfilerDriver.lastFrameIndex;
                    frame++
                )
                {
                    if (!WriteFrame(writer, frame))
                        continue;

                    frames++;
                    markers += WriteMarkers(writer, frame, threads, minMs);
                }
            }

            CommandResult result = CommandResult.Of(
                markers > 0,
                "profile",
                $"{frames} frames, {markers} marker lines, "
                    + ProjectPaths.Display(ProjectPaths.Root, output)
                    + (markers > 0 ? "" : ", nothing recorded for " + string.Join(", ", threads))
            );
            result.ReportPath = ProjectPaths.ReportPath(arguments);
            return result;
        }

        private static bool WriteFrame(TextWriter writer, int frame)
        {
            using RawFrameDataView view = ProfilerDriver.GetRawFrameDataView(frame, 0);

            if (!view.valid)
                return false;

            Line(writer, "F", Text(frame), Text(view.frameTimeMs), Text(view.frameStartTimeMs));
            return true;
        }

        private static int WriteMarkers(
            TextWriter writer,
            int frame,
            HashSet<string> threads,
            float minMs
        )
        {
            int written = 0;

            for (int thread = 0; ; thread++)
            {
                using RawFrameDataView view = ProfilerDriver.GetRawFrameDataView(frame, thread);

                if (!view.valid)
                    return written;

                if (!threads.Contains(view.threadName))
                    continue;

                foreach (var pair in MarkerAccumulator.Accumulate(Samples(view)))
                {
                    MarkerRow row = pair.Value;

                    if (row.Total < minMs)
                        continue;

                    Line(
                        writer,
                        "M",
                        Text(frame),
                        MarkerAccumulator.Cell(view.threadName),
                        MarkerAccumulator.Cell(pair.Key),
                        Text(row.Self),
                        Text(row.Total),
                        Text(row.Calls)
                    );
                    written++;
                }
            }
        }

        private static List<Sample> Samples(RawFrameDataView view) =>
            Enumerable
                .Range(0, view.sampleCount)
                .Select(i => new Sample(
                    view.GetSampleName(i) ?? "(unnamed)",
                    view.GetSampleTimeMs(i),
                    view.GetSampleChildrenCountRecursive(i)
                ))
                .ToList();

        private static void Line(TextWriter writer, params string[] cells) =>
            writer.WriteLine(string.Join("\t", cells));

        private static string Text(double value) =>
            value.ToString("0.###", CultureInfo.InvariantCulture);
    }
}
