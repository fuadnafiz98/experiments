using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

static class Engine {
    [System.Runtime.InteropServices.DllImport("kernel32.dll")]
    static extern bool GlobalMemoryStatusEx([In,Out] ulong[] buffer);
    public static int Parallelism(int processors, long freeMiB) {
        // Reserve 2 GiB and at least one logical processor for foreground work.
        return (int)Math.Max(1L,Math.Min(4L,Math.Min(processors-1L,(freeMiB-2048)/1024)));
    }
    public static int AdaptiveJobs() {
        var info=new ulong[8];
        info[0]=64; // MEMORYSTATUSEX length, followed by memory load and seven 64-bit counters
        if(!GlobalMemoryStatusEx(info)) return 1;
        return Parallelism(Environment.ProcessorCount,(long)(info[2]>>20));
    }
    public const string Docker="docker --host unix:///var/run/docker.sock ";
    public const string List=Docker+"ps -a --no-trunc --format \"{{.ID}}|{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Ports}}\"";
    public static string Target(string distro) {
        if (!Regex.IsMatch(distro, @"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\z") ||
            Regex.IsMatch(distro, "^(docker-desktop|rancher-desktop|podman-machine)", RegexOptions.IgnoreCase))
            throw new ArgumentException("Enter your dedicated WSL distribution name. Check wsl -l -v in PowerShell.");
        return "--distribution "+distro;
    }
    public static string ProjectCheck(string path) {
        ValidateProject(path);
        // Keep Compose from silently discovering a project in a parent folder.
        return "find -H \""+path+"\" -mindepth 1 -maxdepth 1 -regextype posix-extended "
            +"-regex \".*/(docker-)?compose\\.ya?ml\" -xtype f -printf %f\\n";
    }
    public static void CheckProjectFiles(string names) {
        foreach(string name in names.Split('\n'))
            if(Regex.IsMatch(name.TrimEnd('\r'),@"\A(docker-)?compose\.ya?ml\z")) return;
        throw new ArgumentException("No Compose file in that folder. Select the folder containing compose.yaml or docker-compose.yml.");
    }
    static void ValidateProject(string path) {
        if (!Regex.IsMatch(path, @"\A/[a-zA-Z0-9_./ +@-]+\z") || path.Length>512)
            throw new ArgumentException("Enter an absolute Linux project folder, for example /home/lee/src/api.");
    }
    public static string Project(string path,string action) {
        ValidateProject(path);
        return Docker+"compose --project-directory \""+path+"\" "+action;
    }
    public static string Container(string action,string id) {
        if (!Regex.IsMatch(id,@"\A[a-f0-9]{64}\z")) throw new ArgumentException("Select a container first.");
        return Docker+action+" "+id;
    }
    public static string Command(string target,string cmd,bool admin) {
        if (admin && cmd!="systemctl start docker.service" && cmd!="systemctl stop docker.socket docker.service")
            throw new ArgumentException("Unsupported service command.");
        return Target(target)+(admin?" --user root":"")+" --exec "+cmd;
    }
    public static void CheckCpu(string requested,string saved) {
        long actual;
        decimal expected=decimal.Parse(requested,System.Globalization.CultureInfo.InvariantCulture)*1000000000m;
        if(!long.TryParse(saved,out actual)||actual!=expected)
            throw new Exception("CPU change unverified. Expected "+expected+" NanoCPUs, Docker reported "+saved);
    }
    internal static async Task<string> Drain(StreamReader reader) {
        var b=new StringBuilder();
        var buf=new char[4096];
        int n;
        bool truncated=false;
        while ((n=await reader.ReadAsync(buf,0,buf.Length).ConfigureAwait(false))>0) {
            int take=Math.Min(n,524288-b.Length);
            b.Append(buf,0,take);
            if(take<n) truncated=true;
        }
        if(truncated) b.AppendLine("\nOutput truncated. Use the Docker CLI for full results.");
        return b.ToString();
    }
    public static async Task<string> Run(string args,int seconds) {
        var exe=Path.Combine(Environment.SystemDirectory,"wsl.exe");
        if(!File.Exists(exe)) throw new IOException("WSL is unavailable. Install WSL 2 and a dedicated Linux distribution first.");
        using(var p=new Process()) {
            p.StartInfo=new ProcessStartInfo(exe,args) {
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,
                RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8,
                RedirectStandardInput=true
            };
            p.Start();
            p.StandardInput.Close();
            var output=Drain(p.StandardOutput);
            var errors=Drain(p.StandardError);
            if(!await Task.Run(()=>p.WaitForExit(seconds*1000))) {
                try {p.Kill();} catch (InvalidOperationException) {}
                throw new TimeoutException("Timed out. Linux work may continue. Refresh before retrying.");
            }
            var stdout=(await output).Replace("\0","").Trim();
            var stderr=(await errors).Replace("\0","").Trim();
            if(p.ExitCode!=0) throw new Exception(("WSL exit "+p.ExitCode+"\n"+stderr+"\n"+stdout).Trim());
            return (stdout+"\n"+stderr).Trim();
        }
    }
}
