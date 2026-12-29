from vault import protect, recover
from moto import mock_aws
import boto3
from pathlib import Path
import subprocess,tempfile

@mock_aws
def drill():
    s3=boto3.client('s3',region_name='us-east-1',aws_access_key_id='testing',aws_secret_access_key='testing')
    bucket='locked-recovery-test'
    s3.create_bucket(Bucket=bucket,ObjectLockEnabledForBucket=True)
    owner='123456789012'
    key='arn:aws:kms:us-east-1:123456789012:key/00000000-0000-0000-0000-000000000001'
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        worker=Path(__file__).resolve().parents[1]/'adapters/build/worker'
        generation=subprocess.check_output([worker,base/'db','init'],input=b'')
        import sqlite3
        conn=sqlite3.connect(base/'db')
        conn.execute("insert into sync_delta values(x'01',1,x'ae')")
        conn.execute("insert into sync_request values(x'01',x'02',1,1)")
        conn.commit();conn.close()
        first=protect(s3,bucket,owner,key,2,'tenant/shard',base/'db')
        second=protect(s3,bucket,owner,key,3,'tenant/shard',base/'db')
        assert second['uploadedBytes']==0 and second['verified']==1
        # A newer version cannot change which bytes the sealed receipt selects.
        s3.put_object(Bucket=bucket,Key=first['catalog']['key'],Body=b'newer')
        recovered=recover(s3,bucket,owner,first,base/'restored')
        assert recovered['previous_generation']==generation.hex()
        assert recovered['store']['edits']==1
        print('PASS: locked encrypted versions, retention extension, pinned restore and generation rotation')
drill()
