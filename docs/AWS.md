# AWS staging runbook

Single EC2 host with Docker Compose, Caddy TLS, an external authenticated MongoDB replica set and local named volumes. No live deployment was performed. A stack creates billable resources. This is a staging configuration with a single point of failure.

1. Use a staging AWS account and region. Select a public subnet with an internet gateway in the chosen VPC. Supply an approved x86_64 Linux AMI with /dev/xvda as its root, SSM Agent, Docker Engine, Compose v2, unzip and AWS CLI installed. Use an EC2 instance profile with Session Manager access and read access only to the release object and application secret. Require EBS encryption and keep MongoDB restricted to the host or a private connection.
2. From the extracted RepoLens root, set IMAGE, VPC, SUBNET and PROFILE (instance profile name) in your shell. Run the following after reviewing the template.

~~~sh
aws cloudformation validate-template --template-body file://deploy/host.json
aws cloudformation deploy --stack-name repolens-stage --template-file deploy/host.json --parameter-overrides Image=$IMAGE Vpc=$VPC Subnet=$SUBNET InstanceProfile=$PROFILE
aws cloudformation describe-stacks --stack-name repolens-stage --query 'Stacks[0].Outputs'
~~~

3. Point a DNS A record at PublicIP. Allow inbound TCP 80/443 only. Connect to Instance using Session Manager. Transfer the ZIP using a private encrypted S3 object and check its SHA-256 against the report. Unzip into a new release directory. Use a constant Compose project name across releases.
4. Create a Secrets Manager secret repolens/stage containing plain dotenv lines based on .env.example. Set SITE to the bare DNS hostname, CORS_ORIGINS to https://your-host, PRODUCTION=true, COOKIE_SECURE=true, MONGO_URI to an authenticated TLS URI, MONGO_DB_NAME to a dedicated staging DB, separate high-entropy JWT_SECRET and ADMIN_KEY (at least 48 random bytes each), and a persistent Fernet TOKEN_ENCRYPTION_KEY. Configure GitHub OAuth callbacks at https://your-host/api/auth/github/callback and its /connect subpath. Keep ENTERPRISE_AI=false until source disclosure is approved. Then set ENTERPRISE_AI=true, LLM_ENABLED=true, LLM_MODEL, LLM_API_URL (HTTPS) and LLM_API_KEY. Do not commit secrets. Avoid shell tracing.

~~~sh
cd RepoLens
umask 077
aws secretsmanager get-secret-value --secret-id repolens/stage --query SecretString --output text > .env
docker compose --project-directory . -p repolens -f deploy/compose.aws.yml config --quiet
docker compose --project-directory . -p repolens -f deploy/compose.aws.yml up -d --build
docker compose --project-directory . -p repolens -f deploy/compose.aws.yml ps
~~~

5. Check HTTPS /gateway/health and /api/ready. Confirm anonymous /api/orgs returns 401. Test login, two organizations, revocation, private import, AI opt-out and audit with controlled accounts. Confirm named volume permissions for UID 10001. Stop rollout on any failure.
6. Snapshot EBS and back up MongoDB together with writes paused. Rehearse restoration and keep the encryption key separately. Monitor disk, CPU, container restarts, 5xx and backup age. For rollback redeploy the previous release using the same project name and compatible secrets. Restore both stores together if necessary. Never use down -v for an upgrade. Remove unused staging resources after backup, including retained EBS volumes. Before production add high availability, durable workers, central logs and independently reviewed access controls.
