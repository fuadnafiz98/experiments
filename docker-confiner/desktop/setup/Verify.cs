using System;
using System.IO;
using System.Reflection;
using System.Linq;
class Verify {
    static void Main() {
        var a=Assembly.LoadFile(Path.GetFullPath("Install.exe"));
        foreach(var name in new[]{"Confiner.exe","provision.sh"}) {
            using(var src=a.GetManifestResourceStream(name))
            using(var buffer=new MemoryStream()) {
                src.CopyTo(buffer);
                if(!File.ReadAllBytes(name=="Confiner.exe"?name:"setup/"+name).SequenceEqual(buffer.ToArray()))
                    throw new Exception("Payload mismatch");
                Console.WriteLine("PASS embedded "+name);
            }
        }
    }
}
