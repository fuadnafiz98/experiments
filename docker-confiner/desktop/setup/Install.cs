using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Diagnostics;
using System.Reflection;
class Install {
    static string Wsl(string args,bool capture=false,string script=null) {
        var info=new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"wsl.exe"),args) {
            UseShellExecute=false,RedirectStandardInput=script!=null,RedirectStandardOutput=capture
        };
        using(var p=Process.Start(info)) {
            if(script!=null) {
                byte[] bytes=Encoding.UTF8.GetBytes(script.Replace("\r",""));
                p.StandardInput.BaseStream.Write(bytes,0,bytes.Length);
                p.StandardInput.Close();
            }
            string text=capture?p.StandardOutput.ReadToEnd().Replace("\0","").Trim():"";
            p.WaitForExit();
            if(p.ExitCode!=0) throw new Exception("WSL failed: "+args+" "+text);
            return text;
        }
    }
    static Stream Resource(string name) {return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);}
    static void Provision() {
        Wsl("--version");
        var existing=Wsl("--list --quiet",true);
        if(Regex.IsMatch(existing,@"(?im)^\s*ConfinerLab\s*$"))
            throw new Exception("ConfinerLab already exists. Left untouched. See the recovery guide.");
        Console.WriteLine("Complete Ubuntu setup when prompted. If a Linux shell opens, type exit to resume.");
        Wsl("--install --distribution Ubuntu-24.04 --name ConfinerLab --version 2");
        string user=Wsl("-d ConfinerLab --exec id -un",true);
        if(!Regex.IsMatch(user,"^[a-z_][a-z0-9_-]*$") || user=="root")
            throw new Exception("Complete Ubuntu account setup. See the recovery guide.");
        using(var reader=new StreamReader(Resource("provision.sh")))
            Wsl("-d ConfinerLab -u root --exec /bin/bash -s -- "+user,false,reader.ReadToEnd());
        Wsl("-d ConfinerLab --exec docker --host unix:///var/run/docker.sock version");
    }
    static int Main() {
        try {
            string dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Confiner");
            Directory.CreateDirectory(dir);
            string file=Path.Combine(dir,"Confiner.exe");
            string temp=Path.Combine(dir,Guid.NewGuid()+".tmp");
            using(var src=Resource("Confiner.exe"))
            using(var dst=new FileStream(temp,FileMode.CreateNew,FileAccess.Write)) src.CopyTo(dst);
            if(File.Exists(file)) File.Replace(temp,file,null); else File.Move(temp,file);
            Console.WriteLine("Installed "+file);
            Console.WriteLine("Create a NEW ConfinerLab Ubuntu 24.04 WSL 2 distro and install Docker + Compose?");
            Console.WriteLine("Requires current WSL. The Linux account receives root-equivalent Docker access.");
            Console.WriteLine("Use a separate test environment from Docker Desktop. Type YES or Enter for app only.");
            if(Console.ReadLine()=="YES") Provision();
            Process.Start(file);
            return 0;
        } catch(Exception e) {
            Console.Error.WriteLine(e.Message+"\nNo distributions will be removed. See README.md. Press Enter.");
            Console.ReadLine();
            return 1;
        }
    }
}
