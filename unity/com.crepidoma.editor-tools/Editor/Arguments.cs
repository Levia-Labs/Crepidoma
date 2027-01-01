using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace Crepidoma.EditorTools
{
    /// <summary>A refused input. The message names it; a command exits 2 on it.</summary>
    public sealed class UsageException : Exception
    {
        public UsageException(string message)
            : base(message) { }
    }

    /// <summary>
    /// The <c>--name value</c>, <c>--name=value</c> and <c>--flag</c> entries of a command line.
    /// Everything else is Unity's own and is skipped. A value that starts with a dash needs the
    /// <c>=</c> form. Messages name arguments and never repeat a value.
    /// </summary>
    public sealed class Arguments
    {
        private const string Prefix = "--";

        private readonly Dictionary<string, List<string>> _values =
            new Dictionary<string, List<string>>(StringComparer.Ordinal);

        private readonly HashSet<string> _flags = new HashSet<string>(StringComparer.Ordinal);

        private Arguments() { }

        public static Arguments Parse(
            IReadOnlyList<string> commandLine,
            IReadOnlyCollection<string> options,
            IReadOnlyCollection<string> flags
        )
        {
            var result = new Arguments();

            for (int i = 0; i < commandLine.Count; i++)
            {
                string token = commandLine[i];

                if (token.Length <= Prefix.Length || !token.StartsWith(Prefix, StringComparison.Ordinal))
                    continue;

                int equals = token.IndexOf('=');
                string name = token.Substring(0, equals < 0 ? token.Length : equals).Substring(2);
                string value = equals < 0 ? null : token.Substring(equals + 1);

                if (flags.Contains(name))
                {
                    if (value != null)
                        throw new UsageException($"argument --{name} takes no value");

                    result._flags.Add(name);
                    continue;
                }

                if (!options.Contains(name))
                    throw new UsageException($"unknown argument --{name}");

                if (value == null && i + 1 < commandLine.Count && !commandLine[i + 1].StartsWith("-"))
                    value = commandLine[++i];

                if (string.IsNullOrEmpty(value))
                    throw new UsageException($"missing value for --{name}");

                if (!result._values.TryGetValue(name, out List<string> list))
                    result._values[name] = list = new List<string>();

                list.Add(value);
            }

            return result;
        }

        public bool Flag(string name) => _flags.Contains(name);

        public bool Has(string name) => _values.ContainsKey(name);

        public IReadOnlyList<string> All(string name) =>
            _values.TryGetValue(name, out List<string> list) ? list : new List<string>();

        /// <summary>The values of a repeatable argument, each also split on <c>;</c> and <c>,</c>.</summary>
        public IReadOnlyList<string> Split(string name) =>
            All(name)
                .SelectMany(v => v.Split(new[] { ';', ',' }, StringSplitOptions.RemoveEmptyEntries))
                .ToList();

        public string Optional(string name, string fallback = null)
        {
            IReadOnlyList<string> list = All(name);

            if (list.Count > 1)
                throw new UsageException($"argument --{name} is given more than once");

            return list.Count == 1 ? list[0] : fallback;
        }

        public string Required(string name) => Optional(name) ?? throw Missing(name);

        public IReadOnlyList<string> RequiredAll(string name) =>
            Has(name) ? All(name) : throw Missing(name);

        public float Number(string name, float fallback)
        {
            string text = Optional(name);

            if (text == null)
                return fallback;

            return float.TryParse(
                text,
                NumberStyles.Float,
                CultureInfo.InvariantCulture,
                out float number
            )
                ? number
                : throw new UsageException($"argument --{name} is not a number");
        }

        private static UsageException Missing(string name) =>
            new UsageException($"missing required argument --{name}");
    }
}
