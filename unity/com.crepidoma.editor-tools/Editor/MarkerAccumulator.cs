using System;
using System.Collections.Generic;

namespace Crepidoma.EditorTools
{
    /// <summary>One profiler sample; its descendants follow it in the list.</summary>
    internal readonly struct Sample
    {
        internal Sample(string name, float ms, int descendants)
        {
            Name = name;
            Ms = ms;
            Descendants = descendants;
        }

        internal string Name { get; }

        internal float Ms { get; }

        /// <summary>Direct and indirect children.</summary>
        internal int Descendants { get; }
    }

    /// <summary>What one marker cost in one frame of one thread.</summary>
    internal struct MarkerRow
    {
        internal float Self;
        internal float Total;
        internal int Calls;
    }

    /// <summary>Adds up a thread's samples per marker; self time leaves out direct children.</summary>
    internal static class MarkerAccumulator
    {
        private struct Open
        {
            internal int End;
            internal Sample Sample;
            internal float Children;
        }

        internal static Dictionary<string, MarkerRow> Accumulate(IReadOnlyList<Sample> samples)
        {
            var rows = new Dictionary<string, MarkerRow>(StringComparer.Ordinal);
            var stack = new List<Open>();

            for (int i = 0; i < samples.Count; i++)
            {
                Close(rows, stack, i);
                stack.Add(new Open { End = i + 1 + samples[i].Descendants, Sample = samples[i] });
            }

            Close(rows, stack, int.MaxValue);
            return rows;
        }

        /// <summary>A name that cannot split a tab-separated line.</summary>
        internal static string Cell(string name) =>
            name.Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ');

        private static void Close(Dictionary<string, MarkerRow> rows, List<Open> stack, int index)
        {
            while (stack.Count > 0 && stack[stack.Count - 1].End <= index)
            {
                Open done = stack[stack.Count - 1];
                stack.RemoveAt(stack.Count - 1);
                rows.TryGetValue(done.Sample.Name, out MarkerRow row);
                row.Self += done.Sample.Ms - done.Children;
                row.Total += done.Sample.Ms;
                row.Calls++;
                rows[done.Sample.Name] = row;

                if (stack.Count == 0)
                    continue;

                Open parent = stack[stack.Count - 1];
                parent.Children += done.Sample.Ms;
                stack[stack.Count - 1] = parent;
            }
        }
    }
}
