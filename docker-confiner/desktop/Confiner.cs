using System;
using System.Drawing;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Diagnostics;
using System.Linq;

class Confiner : Form {
    readonly Color ink=Color.FromArgb(22,39,57), teal=Color.FromArgb(0,109,99);
    readonly TextBox distro=new TextBox(), path=new TextBox(), output=new TextBox();
    readonly ListView rows=new ListView();
    readonly ComboBox cpu=new ComboBox();
    readonly Panel panel=new Panel();
    Label state, count;
    readonly CheckBox adaptive=new CheckBox{Text="Adaptive Compose parallelism",Checked=true};
    readonly System.Collections.Generic.List<string[]> dataRows=new System.Collections.Generic.List<string[]>();
    bool busy;
    const AnchorStyles Wide=AnchorStyles.Left|AnchorStyles.Right|AnchorStyles.Top;
    const AnchorStyles Low=AnchorStyles.Left|AnchorStyles.Bottom;
    T Put<T>(T c,int x,int y,int w,int h,AnchorStyles a=AnchorStyles.Left|AnchorStyles.Top) where T:Control {
        c.SetBounds(x,y,w,h); c.Anchor=a; panel.Controls.Add(c); return c;
    }
    Label Caption(string txt,int x,int y,int w,int size=10) {
        return Put(new Label{Text=txt,Font=new Font(Font.FontFamily,size,FontStyle.Bold),AutoEllipsis=true},x,y,w,size+20);
    }
    void ButtonAt(string title,int x,int y,int w,Func<Task> action,bool primary=false,bool low=false) {
        var b=Put(new Button{Text=title,FlatStyle=FlatStyle.Flat,BackColor=primary?teal:Color.White,
            ForeColor=primary?Color.White:ink,Cursor=Cursors.Hand},x,y,w,34,low?Low:AnchorStyles.Left|AnchorStyles.Top);
        b.FlatAppearance.BorderColor=primary?teal:Color.FromArgb(196,208,218);
        b.Click+=async delegate {
            if(busy) return;
            busy=true;
            var timer=Stopwatch.StartNew();
            state.Text=title+" …"; state.ForeColor=ink;
            panel.Enabled=false;
            try {
                await action();
                state.Text=title+"  ·  "+timer.ElapsedMilliseconds+" ms"; state.ForeColor=teal;
            } catch(Exception ex) {
                state.Text="Action failed  ·  check output"; state.ForeColor=Color.Firebrick;
                ShowText(ex.Message);
            } finally {panel.Enabled=true; busy=false;}
        };
    }
    bool Confirm(string msg) {
        return MessageBox.Show(this,msg+"\n\nWSL distribution: "+distro.Text,"Confiner",MessageBoxButtons.OKCancel,
            MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.OK;
    }
    void ShowText(string value) {
        output.Text=value.Replace("\r\n","\n").Replace("\n",Environment.NewLine);
        output.Select(0,0);
    }
    Task<string> Call(string cmd,bool privileged=false,int timeout=45) {
        return Engine.Run(Engine.Command(distro.Text,cmd,privileged),timeout);
    }
    void ClearRows() {rows.SelectedIndices.Clear();rows.VirtualListSize=0;dataRows.Clear();count.Text="No snapshot";}
    internal void Render(string data) {
        rows.BeginUpdate();
        int running=0;
        var warnings=new System.Text.StringBuilder();
        try {
            rows.SelectedIndices.Clear();rows.VirtualListSize=0;dataRows.Clear();
            foreach(var line in data.Split('\n')) {
                var f=line.TrimEnd('\r').Split(new[]{'|'},6);
                if(f.Length!=6 || f[0].Length!=64) { warnings.AppendLine(line); continue; }
                if(f[2]=="running") running++;
                dataRows.Add(f);
            }
        } finally {rows.VirtualListSize=dataRows.Count;rows.EndUpdate();rows.Invalidate();}
        count.Text=running+" running   /   "+rows.Items.Count+" total     ·     "+DateTime.Now.ToString("HH:mm:ss");
        if(warnings.ToString().Trim()!="") ShowText(warnings.ToString());
    }
    async Task Snapshot() {
        ClearRows();
        var data=await Call(Engine.List);
        if(data.Contains("Output truncated."))
            throw new Exception("Container list exceeds the display limit. Use docker ps -a to see the full list.");
        Render(data);
    }
    async Task Service(bool start) {
        if(!Confirm(start?"Start Docker as root? Restart policies may launch containers.":"Stop Docker and its socket? This can interrupt all workloads on this engine.")) return;
        ClearRows();
        await Call(start?"systemctl start docker.service":"systemctl stop docker.socket docker.service",true,90);
        ShowText(start?"Docker started.":"Service and socket stopped. WSL may remain active.");
        if(start) await Snapshot();
    }
    async Task Selected(string op,bool change=false) {
        if(rows.SelectedIndices.Count!=1) throw new Exception("Select one container in the list.");
        var item=rows.Items[rows.SelectedIndices[0]];
        string id=(string)item.Tag;
        if(change&&!Confirm("Run "+op+" on "+item.Text+"?"+
            (op.StartsWith("update ")?"\nThis replaces the CPU limit. Removing it may require recreating the container.":"")))return;
        ShowText(await Call(Engine.Container(op,id)));
        if(op.StartsWith("update ")) {
            string saved=await Call(Engine.Container("inspect --format {{.HostConfig.NanoCpus}}",id));
            Engine.CheckCpu(cpu.Text.Split(' ')[0],saved);
            ShowText("Docker saved "+cpu.Text+". Runtime enforcement was not measured.");
        }
        if(change) await Snapshot();
    }
    async Task Compose(string op) {
        if(adaptive.Checked && op=="up -d") op="--parallel "+Engine.AdaptiveJobs()+" "+op;
        string cmd=Engine.Project(path.Text,op);
        if(!Confirm("Run Compose "+op+" in "+path.Text+"? Only run trusted projects."))return;
        Engine.CheckProjectFiles(await Call(Engine.ProjectCheck(path.Text)));
        ShowText(await Call(cmd,false,300));
        await Snapshot();
    }
    public Confiner() {
        Text="Confiner  /  Docker for WSL 2"; StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.Dpi; AutoScaleDimensions=new SizeF(96,96);
        Font=new Font("Segoe UI",10); ForeColor=ink; BackColor=Color.FromArgb(243,247,249);
        ClientSize=new Size(960,720); MinimumSize=Size;
        panel.Size=ClientSize; panel.Dock=DockStyle.Fill; Controls.Add(panel);
        Caption("Confiner",24,16,190,20).ForeColor=teal;
        Caption("DOCKER ENGINE    /    WSL 2",210,28,315,9);
        state=Caption("On demand  ·  no polling",588,26,348);
        state.TextAlign=ContentAlignment.TopRight;state.Anchor=AnchorStyles.Top|AnchorStyles.Right;
        Caption("Distribution",24,77,115);
        Put(distro,144,74,236,30).Text="ConfinerLab";
        distro.TextChanged+=delegate{ClearRows();ShowText("Refresh to connect to the selected distribution.");};
        ButtonAt("Start engine",396,70,130,()=>Service(true),true);
        ButtonAt("Stop engine",534,70,130,()=>Service(false));
        ButtonAt("Version",672,70,110,async ()=>ShowText(await Call(Engine.Docker+"version")));
        ButtonAt("Refresh",790,70,146,async ()=>{ShowText("Container snapshot requested.");await Snapshot();},true);
        Caption("Containers",24,128,165,14);
        count=Caption("No snapshot",199,133,460);
        ButtonAt("Usage",700,121,112,async ()=>ShowText(await Call(Engine.Docker+"stats --no-stream")));
        ButtonAt("Disk usage",820,121,116,async ()=>ShowText(await Call(Engine.Docker+"system df")));
        Put(rows,24,164,912,211,Wide|AnchorStyles.Bottom);
        rows.VirtualMode=true;
        rows.RetrieveVirtualItem+=(sender,e)=>{
            var f=dataRows[e.ItemIndex];
            e.Item=new ListViewItem(new[]{f[1],f[3],f[4],f[5]}){Tag=f[0]};
            if(f[2]=="running") e.Item.ForeColor=teal;
        };
        rows.View=View.Details;rows.FullRowSelect=true;rows.MultiSelect=false;rows.HideSelection=false;
        rows.BorderStyle=BorderStyle.FixedSingle;
        rows.Columns.Add("Name",195);rows.Columns.Add("Status",185);rows.Columns.Add("Image",235);rows.Columns.Add("Ports",260);
        ButtonAt("Start",24,386,90,()=>Selected("start",true),false,true);
        ButtonAt("Stop",122,386,90,()=>Selected("stop",true),false,true);
        ButtonAt("Restart",220,386,100,()=>Selected("restart",true),false,true);
        ButtonAt("Logs",328,386,90,()=>Selected("logs --tail 150"),false,true);
        ButtonAt("Inspect",426,386,100,()=>Selected("inspect"),false,true);
        Put(cpu,580,390,168,28,Low).DropDownStyle=ComboBoxStyle.DropDownList;
        cpu.Items.AddRange(new[]{"0.25 CPU","0.5 CPU","1 CPU","2 CPUs"});cpu.SelectedIndex=1;
        ButtonAt("Apply CPU limit",756,386,180,()=>Selected("update --cpus "+cpu.Text.Split(' ')[0],true),false,true);
        Caption("Compose folder in Linux",24,445,222).Anchor=Low;
        Put(path,250,443,416,28,Low);
        ButtonAt("Up",680,438,124,()=>Compose("up -d"),true,true);
        ButtonAt("Stop project",812,438,124,()=>Compose("stop"),false,true);
        Put(adaptive,640,484,296,30,Low);
        Caption("Output",24,491,230).Anchor=Low;
        Put(output,24,520,912,176,Low|AnchorStyles.Right);
        output.Multiline=true;output.Height=176;output.ReadOnly=true;output.ScrollBars=ScrollBars.Both;output.WordWrap=false;
        output.BackColor=ink;output.ForeColor=Color.FromArgb(194,242,230);output.Font=new Font("Consolas",10);
        ShowText("Enter your dedicated WSL 2 distribution above.\nUse Refresh for a running engine or Start engine to launch Docker.\n\nClosing Confiner leaves workloads running.");
        FormClosing+=(s,e)=>{if(busy)e.Cancel=true;};
    }
    [STAThread] static void Main() {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Confiner());
    }
}
