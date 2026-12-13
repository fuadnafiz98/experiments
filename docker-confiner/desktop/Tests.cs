using System;
using System.Drawing;
using System.Windows.Forms;
using System.Linq;
using System.IO;
using System.Text;

class Tests {
    static void Check(bool ok,string message) {if(!ok) throw new Exception(message);Console.WriteLine("PASS "+message);}
    static void Reject(Action a,string message) {
        try{a();}catch(ArgumentException){Check(true,message);return;}
        throw new Exception(message);
    }
    [STAThread] static void Main() {
        Reject(()=>Engine.Target("docker-desktop"),"managed distro");
        Reject(()=>Engine.Target("foo --user root"),"option injection");
        Reject(()=>Engine.Project("/home/me/\"bad","stop"),"quote rejection");
        Reject(()=>Engine.Container("start","-a"),"invalid ID");
        Reject(()=>Engine.Command("Lab","docker ps",true),"privilege guard");
        Check(Engine.Project("/home/me/api project","up -d").Contains("\"/home/me/api project\""),"spaces");
        Check(Engine.Command("Lab",Engine.List,false).StartsWith("--distribution Lab --exec docker --host unix:///var/run/docker.sock"),"local socket");
        Engine.CheckCpu("0.5","500000000");
        bool mismatch=false;
        try{Engine.CheckCpu("1","500000000");}catch(Exception){mismatch=true;}
        Check(mismatch,"CPU mismatch detected");
        Check(Engine.Parallelism(32,1024)==1,"low memory");
        Check(Engine.Parallelism(2,8192)==1,"CPU reserve");
        Check(Engine.Parallelism(8,6144)==4,"memory reserve");
        Check(Engine.Parallelism(64,64000)==4,"upper bound");
        Reject(()=>Engine.ProjectCheck("../parent"),"relative Compose path");
        Reject(()=>Engine.CheckProjectFiles("compose.override.yaml"),"no parent project fallback");
        Engine.CheckProjectFiles("compose.yaml\r\n");
        Engine.CheckProjectFiles("docker-compose.yml");
        Check(Engine.ProjectCheck("/a b").Contains("\"/a b\""),"quoted Compose preflight");
        foreach(int length in new[]{524288,524289}) {
            using(var reader=new StreamReader(new MemoryStream(Encoding.UTF8.GetBytes(new string('x',length))))) {
                var text=Engine.Drain(reader).GetAwaiter().GetResult();
                Check(text.Contains("Output truncated.")==(length>524288),"output bound "+length);
            }
        }
        if(Environment.OSVersion.Platform==PlatformID.Win32NT) {
            int jobs=Engine.AdaptiveJobs();
            Check(jobs>=1 && jobs<=4,"Windows memory query");
        }
        Application.EnableVisualStyles();
        using(var f=new Confiner()) {
            f.Show();Application.DoEvents();
            var controls=f.Controls[0].Controls;
            var list=controls.OfType<ListView>().Single();
            Check(list.Items.Count==0,"initial state");
            f.Render(new string('a',64)+"|api|running|Up 3 minutes|example/api:dev|8080/tcp\n"+new string('b',64)+"|jobs|exited|Exited (0)|example/worker|");
            Check(list.Items.Count==2,"container parsing");
            var log=controls.OfType<TextBox>().Single(x=>x.Multiline);
            Check(log.Height>100,"output height");
            if(Environment.GetEnvironmentVariable("CONFINER_CAPTURE")=="1") using(var bmp=new Bitmap(f.ClientSize.Width,f.ClientSize.Height)) {
                Application.DoEvents();
                using(var g=Graphics.FromImage(bmp))g.CopyFromScreen(f.PointToScreen(Point.Empty),Point.Empty,f.ClientSize);bmp.Save("smoke.png");
            }
            var data=string.Join("\n",Enumerable.Range(0,3000).Select(i=>i.ToString("x64")+"|app"+i+"|running|Up|image|"));
            var timer=System.Diagnostics.Stopwatch.StartNew();
            f.Render(data);
            Application.DoEvents();
            Console.WriteLine("3000 row snapshot ms: "+timer.ElapsedMilliseconds);
            Check(list.Items[2999].Text=="app2999","virtual row lookup");
            list.SelectedIndices.Add(10);
            f.Render(data);
            Check(list.SelectedIndices.Count==0,"refresh clears selection");
            int old=list.Height;f.Height+=100;Application.DoEvents();
            Check(list.Height>old,"resize");
            controls.OfType<TextBox>().Single(x=>x.Text=="ConfinerLab").Text="--invalid";
            Check(list.Items.Count==0,"stale selection cleared");
            controls.OfType<Button>().Single(x=>x.Text=="Refresh").PerformClick();
            Check(log.Text.Contains("distribution name"),"failure recovery");
        }
    }
}
