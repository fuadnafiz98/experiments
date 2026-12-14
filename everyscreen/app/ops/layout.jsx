import Link from 'next/link'
import './ops.css'
export default function Ops({children}){
 return <main className="ops"><header><b>● Relay</b><Link href="/ops">Queue</Link><Link href="/ops/report">Report</Link></header>{children}</main>
}
