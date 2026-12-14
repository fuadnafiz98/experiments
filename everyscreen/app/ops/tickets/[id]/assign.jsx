'use client'
import {useState} from 'react'
export default function Assign(){
 const [assigned,toggle]=useState(false)
 return <button onClick={()=>toggle(!assigned)}>{assigned?'Assigned to me':'Assign to me'}</button>
}
