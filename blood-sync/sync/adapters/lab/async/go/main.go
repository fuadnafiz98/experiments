package main

import (
	"bufio"
	"encoding/binary"
	"io"
	"net"
	"os"
	"runtime"
	"strconv"
	"time"
)

func serve(c net.Conn, size int) {
	defer c.Close()
	r := bufio.NewReaderSize(c, size)
	var b []byte
	for {
		var h [4]byte
		if _, e := io.ReadFull(r, h[:]); e != nil {
			return
		}
		n := int(binary.LittleEndian.Uint32(h[:]))
		if cap(b) < n+4 {
			b = make([]byte, n+4)
		}
		b = b[:n+4]
		copy(b, h[:])
		if _, e := io.ReadFull(r, b[4:]); e != nil {
			return
		}
		if d := binary.LittleEndian.Uint32(b[4:]); d > 0 {
			time.Sleep(time.Duration(d) * time.Millisecond)
		}
		if _, e := c.Write(b); e != nil {
			return
		}
	}
}
func main() {
	runtime.GOMAXPROCS(1)
	size := 4096
	if len(os.Args) > 2 {
		size, _ = strconv.Atoi(os.Args[2])
	}
	l, e := net.Listen("tcp", "127.0.0.1:"+os.Args[1])
	if e != nil {
		panic(e)
	}
	for {
		c, e := l.Accept()
		if e != nil {
			panic(e)
		}
		go serve(c, size)
	}
}
