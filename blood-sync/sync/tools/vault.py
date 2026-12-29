"""Opt-in protected S3 backup with version-specific, verified recovery."""
import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import time
import boto3
from recovery import require, sync_path
from s3_snapshot import upload, restore, get, digest


class Vault:
    def __init__(self, client, bucket, owner, kms_key, days):
        self.client, self.bucket, self.key = client, bucket, kms_key
        self.versions = {}
        self.args = dict(Bucket=bucket, ExpectedBucketOwner=owner)
        require(1 <= days <= 3650 and len(owner)==12 and owner.isdecimal(), 'invalid policy')
        require(kms_key.startswith('arn:aws:kms:') and ':key/' in kms_key, 'specify the KMS key ARN')
        self.until = datetime.now(timezone.utc).replace(microsecond=0)+timedelta(days=days)
        require(client.get_bucket_versioning(**self.args).get('Status')=='Enabled','versioning required')
        lock=client.get_object_lock_configuration(**self.args)['ObjectLockConfiguration']
        require(lock['ObjectLockEnabled']=='Enabled','Object Lock required')

    def check(self, key, meta):
        require(meta.get('ServerSideEncryption')=='aws:kms' and meta.get('SSEKMSKeyId')==self.key,
                'wrong encryption policy')
        version=meta.get('VersionId')
        require(version and version!='null','missing version')
        require(meta.get('ObjectLockMode')=='COMPLIANCE','missing retention lock')
        if meta['ObjectLockRetainUntilDate']<self.until:
            self.client.put_object_retention(**self.args, Key=key,VersionId=version,
                Retention=dict(Mode='COMPLIANCE',RetainUntilDate=self.until))
            verified=self.client.head_object(**self.args,Key=key,VersionId=version)
            require(verified['ObjectLockRetainUntilDate']>=self.until,'retention too short')
        self.versions[key]=version

    def head_object(self, Bucket, Key, **kw):
        require(Bucket==self.bucket,'unexpected bucket')
        meta=self.client.head_object(**self.args,Key=Key,**kw)
        self.check(Key,meta)
        return meta

    def put_object(self, Bucket, Key, **kw):
        require(Bucket==self.bucket,'unexpected bucket')
        result=self.client.put_object(**self.args,Key=Key,ServerSideEncryption='aws:kms',ChecksumAlgorithm='SHA256',
            SSEKMSKeyId=self.key,ObjectLockMode='COMPLIANCE',
            ObjectLockRetainUntilDate=self.until,**kw)
        self.check(Key,self.client.head_object(**self.args,Key=Key,VersionId=result['VersionId']))
        return result

    def get_object(self, Bucket, Key):
        require(Bucket==self.bucket,'unexpected bucket')
        if Key not in self.versions:
            self.head_object(Bucket,Key)
        return self.client.get_object(**self.args,Key=Key,VersionId=self.versions[Key])


def recover(client,bucket,owner,receipt,target):
    cat=receipt['catalog']
    obj=client.get_object(Bucket=bucket,ExpectedBucketOwner=owner,Key=cat['key'],VersionId=cat['version'])
    raw=obj['Body'].read()
    require(digest(raw)==cat['sha256'],'untrusted catalog')
    record=json.loads(raw)

    class Pinned:
        def get_object(self,Bucket,Key):
            require(Bucket==bucket,'unexpected bucket')
            return client.get_object(Bucket=bucket,ExpectedBucketOwner=owner,Key=Key,
                                     VersionId=record['versions'][Key])

    return restore(Pinned(),bucket,record['prefix'],record['snapshot'],target)


def protect(client,bucket,owner,kms,days,prefix,db):
    require(prefix and prefix==prefix.strip('/'),'use an explicit shard prefix')
    v=Vault(client,bucket,owner,kms,days)
    result=upload(v,bucket,prefix,db)
    catalog=json.dumps(dict(prefix=prefix,snapshot=result['snapshot'],versions=v.versions),
                       sort_keys=True).encode()
    key=f'{prefix}/catalog/{digest(catalog)}'
    version=v.put_object(bucket,key,Body=catalog,IfNoneMatch='*')['VersionId']
    result['catalog']=dict(key=key,version=version,sha256=digest(catalog))
    start=time.monotonic()
    with tempfile.TemporaryDirectory() as work:
        restored=recover(client,bucket,owner,result,Path(work)/'drill')
        result['verified']=restored['store']['edits']
        result['sourceGeneration']=restored['previous_generation']
    result['restoreSeconds']=round(time.monotonic()-start,3)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config')
    parser.add_argument('--recover',metavar='RECEIPT')
    parser.add_argument('--destination')
    args=parser.parse_args()
    cfg=json.loads(Path(args.config).read_text())
    session=boto3.Session(profile_name=cfg['profile'])
    client=session.client('s3')
    bucket,owner=cfg['bucket'],cfg['owner']
    if args.recover:
        require(args.destination,'new recovery directory required')
        print(json.dumps(recover(client,bucket,owner,json.loads(Path(args.recover).read_text()),args.destination)))
    else:
        require(session.client('sts').get_caller_identity()['Account']!=owner,'use a separate vault account')
        directory=Path(cfg['receipts'])
        require(directory.is_dir(),'missing receipt directory')
        result=protect(client,bucket,owner,cfg['kmsKey'],cfg['retentionDays'],cfg['prefix'],cfg['database'])
        path=directory/(result['snapshot']+'.json')
        with path.open('x') as out:
            json.dump(result,out)
        sync_path(path)
        marker=directory/'verified.tmp'
        marker.write_text(path.name)
        sync_path(marker)
        marker.replace(directory/'verified')
        sync_path(directory)
        print(json.dumps(result))
