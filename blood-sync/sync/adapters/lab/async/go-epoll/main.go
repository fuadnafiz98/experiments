package main

import (
	"container/heap"
	"encoding/binary"
	"net"
	"os"
	"runtime"
	"syscall"
	"time"
)

type conn struct {
	rest, out []byte
	late      bool
}
type item struct {
	at time.Time
	fd int
}
type queue []item

func (q queue) Len() int           { return len(q) }
func (q queue) Less(i, j int) bool { return q[i].at.Before(q[j].at) }
func (q queue) Swap(i, j int)      { q[i], q[j] = q[j], q[i] }
func (q *queue) Push(x any)        { *q = append(*q, x.(item)) }
func (q *queue) Pop() any          { o := *q; x := o[len(o)-1]; *q = o[:len(o)-1]; return x }
func main() {
	runtime.GOMAXPROCS(1)
	runtime.LockOSThread()
	l, e := net.Listen("tcp", "127.0.0.1:"+os.Args[1])
	if e != nil {
		panic(e)
	}
	f, _ := l.(*net.TCPListener).File()
	lfd := int(f.Fd())
	syscall.SetNonblock(lfd, true)
	ep, _ := syscall.EpollCreate1(0)
	syscall.EpollCtl(ep, syscall.EPOLL_CTL_ADD, lfd, &syscall.EpollEvent{Events: syscall.EPOLLIN, Fd: int32(lfd)})
	conns := make([]conn, 0)
	buf := make([]byte, 65536)
	ev := make([]syscall.EpollEvent, 256)
	var late queue
	put := func(fd int, b []byte) {
		c := &conns[fd]
		if len(c.out) > 0 {
			c.out = append(c.out, b...)
			return
		}
		n, e := syscall.Write(fd, b)
		if e != nil && e != syscall.EAGAIN {
			return
		}
		if n < 0 {
			n = 0
		}
		if n < len(b) {
			c.out = append([]byte(nil), b[n:]...)
			syscall.EpollCtl(ep, syscall.EPOLL_CTL_MOD, fd, &syscall.EpollEvent{Events: syscall.EPOLLIN | syscall.EPOLLOUT, Fd: int32(fd)})
		}
	}
	for {
		wait := -1
		if len(late) > 0 {
			wait = int((time.Until(late[0].at) + 999999) / time.Millisecond)
			if wait < 0 {
				wait = 0
			}
		}
		n, e := syscall.EpollWait(ep, ev, wait)
		if e != nil && e != syscall.EINTR {
			panic(e)
		}
		for i := 0; i < n; i++ {
			fd := int(ev[i].Fd)
			if fd == lfd {
				for {
					c, _, e := syscall.Accept4(lfd, syscall.SOCK_NONBLOCK|syscall.SOCK_CLOEXEC)
					if e != nil {
						break
					}
					syscall.SetsockoptInt(c, syscall.IPPROTO_TCP, syscall.TCP_NODELAY, 1)
					for len(conns) <= c {
						conns = append(conns, conn{})
					}
					conns[c] = conn{}
					syscall.EpollCtl(ep, syscall.EPOLL_CTL_ADD, c, &syscall.EpollEvent{Events: syscall.EPOLLIN, Fd: int32(c)})
				}
				continue
			}
			c := &conns[fd]
			if ev[i].Events&syscall.EPOLLOUT != 0 && len(c.out) > 0 {
				b := c.out
				c.out = nil
				put(fd, b)
				if len(c.out) == 0 {
					syscall.EpollCtl(ep, syscall.EPOLL_CTL_MOD, fd, &syscall.EpollEvent{Events: syscall.EPOLLIN, Fd: int32(fd)})
				}
			}
			if ev[i].Events&^syscall.EPOLLOUT == 0 {
				continue
			}
			k := copy(buf, c.rest)
			m, e := syscall.Read(fd, buf[k:])
			if e == syscall.EAGAIN {
				continue
			}
			if m <= 0 {
				syscall.Close(fd)
				*c = conn{}
				continue
			}
			m += k
			at := 0
			var d uint32
			for m-at >= 8 {
				s := int(binary.LittleEndian.Uint32(buf[at:])) + 4
				if m-at < s {
					break
				}
				d = binary.LittleEndian.Uint32(buf[at+4:])
				at += s
			}
			if at < m {
				c.rest = append([]byte(nil), buf[at:m]...)
			} else {
				c.rest = nil
			}
			if at == 0 {
				continue
			}
			if d > 0 {
				c.out = append(c.out, buf[:at]...)
				c.late = true
				heap.Push(&late, item{time.Now().Add(time.Duration(d) * time.Millisecond), fd})
			} else {
				put(fd, buf[:at])
			}
		}
		for len(late) > 0 && !time.Now().Before(late[0].at) {
			x := heap.Pop(&late).(item)
			b := conns[x.fd].out
			conns[x.fd].out = nil
			put(x.fd, b)
		}
	}
}
