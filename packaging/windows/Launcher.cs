// Запускает встроенный Python с приложением. Собирается csc из .NET Framework, поэтому синтаксис C# 5.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Text;

static class Launcher
{
    const int WatchMilliseconds = 60000;
    const long LogLimit = 1000000;
    const int StdOutput = -11, StdError = -12;
    const uint IconError = 0x10, SetForeground = 0x10000;

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int MessageBoxW(IntPtr owner, string text, string caption, uint type);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern bool DeleteFileW(string path);

    [DllImport("kernel32.dll")]
    static extern bool SetStdHandle(int which, IntPtr handle);

    static int Main(string[] args)
    {
        string exe = Process.GetCurrentProcess().MainModule.FileName;
        string home = Path.GetDirectoryName(exe);
        string app = Path.Combine(home, "app");
        var arguments = new List<string>(args);
        string data = DataFolder(home, arguments);
        string log = Path.Combine(data, "logs", "start.log");
        try
        {
            string python = Path.Combine(app, "pythonw.exe");
            if (!File.Exists(python))
                return Fail("Рядом с Петиткой нет папки app. Распакуйте архив целиком и запустите Петитку из распакованной папки.", null);
            Directory.CreateDirectory(Path.GetDirectoryName(log));
            Unblock(app);
            return Run(python, exe, arguments, log);
        }
        catch (Exception error)
        {
            return Fail(error.Message, File.Exists(log) ? log : null);
        }
    }

    // Папка "Данные" рядом с программой включает переносной режим.
    static string DataFolder(string home, List<string> arguments)
    {
        int given = arguments.FindIndex(a => a == "--data" || a.StartsWith("--data="));
        if (given >= 0)
        {
            if (arguments[given] != "--data") return Path.GetFullPath(arguments[given].Substring("--data=".Length));
            if (given + 1 < arguments.Count) return Path.GetFullPath(arguments[given + 1]);
        }
        string portable = Path.Combine(home, "Данные");
        if (given < 0 && Directory.Exists(portable))
        {
            arguments.Add("--data");
            arguments.Add(portable);
            return portable;
        }
        return Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "Petitka");
    }

    // Проводник помечает файлы из скачанного архива, и .NET отказывается загружать такие библиотеки окна.
    static void Unblock(string app)
    {
        string site = Path.Combine(app, "Lib", "site-packages");
        foreach (string package in new[] { "webview", "pythonnet", "clr_loader" })
        {
            string folder = Path.Combine(site, package);
            if (!Directory.Exists(folder)) continue;
            foreach (string file in Directory.EnumerateFiles(folder, "*.dll", SearchOption.AllDirectories))
                DeleteFileW(file + ":Zone.Identifier");
        }
    }

    static int Run(string python, string exe, List<string> arguments, string log)
    {
        if (File.Exists(log) && new FileInfo(log).Length > LogLimit)
            try { File.Delete(log); } catch (IOException) { }
        using (var stream = new FileStream(log, FileMode.OpenOrCreate, FileSystemRights.AppendData,
            FileShare.ReadWrite | FileShare.Delete | FileShare.Inheritable, 4096, FileOptions.None))
        {
            byte[] title = Encoding.UTF8.GetBytes("--- " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "\r\n");
            stream.Write(title, 0, title.Length);
            stream.Flush();
            long started = new FileInfo(log).Length;
            IntPtr handle = stream.SafeFileHandle.DangerousGetHandle();
            SetStdHandle(StdOutput, handle);
            SetStdHandle(StdError, handle);

            var command = new[] { "-X", "utf8", "-m", "petitka" }.Concat(arguments).Select(Quote);
            var info = new ProcessStartInfo(python, string.Join(" ", command));
            info.UseShellExecute = false;
            // Перенаправление ввода заставляет .NET передать дочернему процессу и наш журнал.
            info.RedirectStandardInput = true;
            info.EnvironmentVariables["PETITKA_LAUNCHER"] = exe;
            using (Process process = Process.Start(info))
            {
                process.StandardInput.Close();
                if (!process.WaitForExit(WatchMilliseconds) || process.ExitCode == 0) return 0;
                Fail(Reason(log, started, process.ExitCode), log);
                return process.ExitCode;
            }
        }
    }

    // Последняя строка, которую приложение успело написать: у ошибок Python это сама причина.
    static string Reason(string log, long started, int code)
    {
        using (var stream = new FileStream(log, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        {
            stream.Seek(started, SeekOrigin.Begin);
            string last = new StreamReader(stream, Encoding.UTF8).ReadToEnd().Split('\n').Select(line => line.Trim())
                .LastOrDefault(line => line.Length > 0);
            return last ?? "Программа закрылась сразу после запуска, код " + code + ".";
        }
    }

    static int Fail(string reason, string log)
    {
        string text = "Петитка не смогла запуститься.\n\nПричина: " + reason;
        if (log != null) text += "\n\nПодробности записаны в файл:\n" + log;
        MessageBoxW(IntPtr.Zero, text, "Петитка", IconError | SetForeground);
        return 1;
    }

    static string Quote(string argument)
    {
        if (argument.Length > 0 && argument.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) return argument;
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char symbol in argument)
        {
            if (symbol == '\\') { slashes++; continue; }
            result.Append('\\', symbol == '"' ? slashes * 2 + 1 : slashes).Append(symbol);
            slashes = 0;
        }
        return result.Append('\\', slashes * 2).Append('"').ToString();
    }
}
