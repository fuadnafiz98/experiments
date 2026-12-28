"""Incremental transfer of sealed SQLite snapshots to one trusted S3 prefix."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import boto3
from botocore.exceptions import ClientError
from recovery import copy_store, require, checksum

BLOCK = 1024 * 1024

def digest(data):
    return hashlib.sha256(data).hexdigest()

def get(client,bucket,key,limit):
    response=client.get_object(Bucket=bucket, Key=key)
    stream=response['Body']
    try:
        require(response['ContentLength']<=limit,'oversize object')
        value=stream.read()
        require(len(value)==response['ContentLength'],'short object')
        return value
    finally:
        stream.close()

def upload(client,bucket,prefix,source):
    with tempfile.TemporaryDirectory() as work:
        snapshot=Path(work)/'snapshot'
        meta=copy_store(source,snapshot)
        blocks=[]
        transferred=0
        with (snapshot/'store.db').open('rb') as f:
            while data:=f.read(BLOCK):
                name=digest(data)
                key=f'{prefix}/chunks/{name}'
                expected=base64.b64encode(bytes.fromhex(name)).decode()
                blocks.append(name)
                try:
                    found=client.head_object(Bucket=bucket,Key=key,ChecksumMode='ENABLED')
                    require(found['ContentLength']==len(data),'existing chunk size mismatch')
                    if 'ChecksumSHA256' in found:
                        require(found['ChecksumSHA256']==expected,'existing chunk checksum mismatch')
                    else:
                        require(get(client,bucket,key,BLOCK)==data,'existing chunk corrupted')
                except ClientError as error:
                    if error.response['ResponseMetadata']['HTTPStatusCode']!=404:
                        raise
                    try:
                        client.put_object(Bucket=bucket,Key=key,Body=data,IfNoneMatch='*',ChecksumSHA256=expected)
                        transferred+=len(data)
                    except ClientError as race:
                        if race.response['ResponseMetadata']['HTTPStatusCode']!=412:
                            raise
                        require(get(client,bucket,key,BLOCK)==data,'concurrent upload mismatch')
        raw=json.dumps(dict(format=1,meta=meta,blocks=blocks),sort_keys=True).encode()
        require(len(raw)<=16*1024*1024,'manifest exceeds limit')
        ident=digest(raw)
        client.put_object(Bucket=bucket,Key=f'{prefix}/snapshots/{ident}',Body=raw,IfNoneMatch='*')
        return dict(snapshot=ident,blocks=len(blocks),uploadedBytes=transferred)

def restore(client,bucket,prefix,ident,dest):
    raw=get(client,bucket,f'{prefix}/snapshots/{ident}',16*1024*1024)
    require(digest(raw)==ident,'invalid manifest')
    spec=json.loads(raw)
    require(spec['format']==1 and spec['blocks'],'invalid snapshot')
    with tempfile.TemporaryDirectory() as work:
        snapshot=Path(work)
        path=snapshot/'store.db'
        with path.open('wb') as f:
            for name in spec['blocks']:
                require(len(name)==64 and all(c in '0123456789abcdef' for c in name),'bad digest')
                data=get(client,bucket,f'{prefix}/chunks/{name}',BLOCK)
                require(digest(data)==name,'chunk corrupted')
                f.write(data)
        require(checksum(path)==spec['meta']['sha256'],'file digest mismatch')
        (snapshot/'READY.json').write_text(json.dumps(spec['meta']))
        return copy_store(snapshot,dest,True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('bucket')
    p.add_argument('prefix')
    p.add_argument('path',help='live DB file, or NEW destination directory with --restore')
    p.add_argument('--restore',metavar='SNAPSHOT_ID')
    args=p.parse_args()
    client=boto3.client('s3')
    prefix=args.prefix.strip('/')
    require(prefix,'use a dedicated prefix')
    if args.restore:
        result=restore(client,args.bucket,prefix,args.restore,args.path)
    else:
        result=upload(client,args.bucket,prefix,args.path)
    print(json.dumps(result,indent=2))
