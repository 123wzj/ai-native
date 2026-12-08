#!/bin/sh
set -eu
mc alias set admin http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null
mc mb --ignore-existing "admin/$S3_BUCKET" >/dev/null
mc anonymous set none "admin/$S3_BUCKET" >/dev/null
cat >/tmp/arcade-policy.json <<EOF
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["s3:ListBucket"],"Resource":["arn:aws:s3:::$S3_BUCKET"]},
 {"Effect":"Allow","Action":["s3:GetObject","s3:PutObject","s3:DeleteObject"],"Resource":["arn:aws:s3:::$S3_BUCKET/*"]}
]}
EOF
mc admin policy create admin arcade-app /tmp/arcade-policy.json >/dev/null
if ! mc admin user info admin "$S3_ACCESS_KEY" >/dev/null 2>&1; then
    mc admin user add admin "$S3_ACCESS_KEY" "$S3_SECRET_KEY" >/dev/null
fi
mc admin policy attach admin arcade-app --user "$S3_ACCESS_KEY" >/dev/null 2>&1 || true
mc alias set application http://minio:9000 "$S3_ACCESS_KEY" "$S3_SECRET_KEY" >/dev/null
printf 'ready' >/tmp/arcade-probe
mc cp /tmp/arcade-probe "application/$S3_BUCKET/.health/probe" >/dev/null
test "$(mc cat "application/$S3_BUCKET/.health/probe")" = ready
mc rm "application/$S3_BUCKET/.health/probe" >/dev/null
printf 'Private bucket and scoped identity verified\n'
