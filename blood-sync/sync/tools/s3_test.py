import os, sqlite3, tempfile, subprocess, json
from pathlib import Path
from contextlib import closing
from moto import mock_aws
from s3_snapshot import upload, restore, get, boto3

@mock_aws
def exercise():
    client=boto3.client('s3',region_name='us-east-1',aws_access_key_id='testing',aws_secret_access_key='testing')
    bucket='sync-test-local'
    client.create_bucket(Bucket=bucket)
    with tempfile.TemporaryDirectory() as work:
        base=Path(work)
        db=base/'db'
        worker=Path(__file__).resolve().parents[1]/'adapters/build/worker'
        generation=subprocess.check_output([worker,db,'init'],input=b'')
        assert len(generation)==16
        with closing(sqlite3.connect(db)) as conn:
            def add(i):
                conn.execute('insert into sync_delta values(?,?,?)',(b'r',i,os.urandom(60000)))
                conn.execute('insert into sync_request values(?,?,?,?)',(b'r',str(i).encode(),i,i))
            for i in range(1,81):
                add(i)
            conn.commit()
            first=upload(client,bucket,'one',db)
            add(81)
            conn.commit()
            second=upload(client,bucket,'one',db)
            assert 0<second['uploadedBytes']<first['uploadedBytes']
        for index,snapshot in enumerate([first,second]):
            result=restore(client,bucket,'one',snapshot['snapshot'],base/str(index))
            assert result['store']['edits']==80+index
            assert result['store']['generation']!=generation.hex()
        manifest=json.loads(get(client,bucket,'one/snapshots/'+second['snapshot'],65536))
        key='one/chunks/'+manifest['blocks'][0]
        client.put_object(Bucket=bucket,Key=key,Body=b'bad')
        try:
            restore(client,bucket,'one',second['snapshot'],base/'corrupt')
        except ValueError as err:
            assert 'chunk corrupted' in str(err)
        else:
            raise AssertionError('restore accepted damaged chunk')
        assert not (base/'corrupt').exists()
        print('PASS: two snapshots, fresh generations, corrupt chunk refused',first,second)
exercise()
