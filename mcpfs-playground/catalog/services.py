"""Definitions for the synthetic service catalog.

Each service becomes one stdio MCP server. Every entity in a service gets the
same set of tools (list, get, search, create, update, delete), so 50 services
with about seven entities each produce roughly 2,100 tools.

Field names carry their type: `*_at` is a timestamp, `amount`/`total`/`*_usd`
is money, `*_count`/`size`/`priority` is an integer, `status` uses the
entity's statuses, `is_*` is a boolean, and anything else is a string.
"""

from __future__ import annotations

# service: (title, description, {entity: (fields, statuses)})
SERVICES: dict[str, tuple[str, str, dict[str, tuple[list[str], list[str]]]]] = {
    "code-hosting": ("Code hosting", "Git repositories, pull requests, and CI runs.", {
        "repository": (["name", "owner", "default_branch", "language", "stars_count", "is_private"], ["active", "archived"]),
        "pull_request": (["title", "repository", "author", "base_branch", "head_branch", "review_count"], ["open", "merged", "closed", "draft"]),
        "issue": (["title", "repository", "author", "assignee", "label", "comment_count"], ["open", "closed"]),
        "branch": (["name", "repository", "last_commit", "is_protected"], ["active", "stale"]),
        "commit": (["message", "repository", "author", "sha", "additions_count"], ["verified", "unverified"]),
        "release": (["tag", "repository", "author", "notes"], ["published", "draft", "prerelease"]),
        "workflow_run": (["workflow", "repository", "branch", "duration_seconds_count", "trigger"], ["success", "failure", "cancelled", "running"]),
    }),
    "ticketing": ("Ticketing", "Projects, tickets, sprints, and boards.", {
        "ticket": (["title", "project", "reporter", "assignee", "priority", "story_points_count"], ["todo", "in_progress", "in_review", "done"]),
        "project": (["name", "key", "lead", "category"], ["active", "archived"]),
        "sprint": (["name", "project", "goal", "ticket_count"], ["planned", "active", "closed"]),
        "epic": (["title", "project", "owner", "ticket_count"], ["open", "done"]),
        "comment": (["ticket", "author", "body"], ["visible", "hidden"]),
        "board": (["name", "project", "column_count"], ["active", "archived"]),
        "worklog": (["ticket", "author", "hours_count", "note"], ["logged", "approved"]),
    }),
    "team-chat": ("Team chat", "Channels, messages, and user groups.", {
        "channel": (["name", "topic", "owner", "member_count", "is_private"], ["active", "archived"]),
        "message": (["channel", "author", "text", "reaction_count"], ["sent", "edited", "deleted"]),
        "user": (["name", "email", "title", "timezone"], ["active", "away", "deactivated"]),
        "thread": (["channel", "root_message", "reply_count"], ["open", "resolved"]),
        "reminder": (["user", "text", "due_at"], ["pending", "done"]),
        "user_group": (["name", "handle", "member_count"], ["enabled", "disabled"]),
    }),
    "payments": ("Payments", "Customers, invoices, charges, refunds, and subscriptions.", {
        "customer": (["name", "email", "country", "balance_usd"], ["active", "delinquent", "closed"]),
        "invoice": (["customer", "amount", "currency", "due_at", "line_item_count"], ["draft", "open", "paid", "void", "uncollectible"]),
        "charge": (["customer", "amount", "currency", "card_last4", "description"], ["succeeded", "failed", "pending"]),
        "refund": (["charge", "amount", "reason"], ["pending", "succeeded", "failed"]),
        "subscription": (["customer", "plan", "amount", "renews_at"], ["active", "trialing", "past_due", "canceled"]),
        "payout": (["destination", "amount", "currency", "arrives_at"], ["pending", "paid", "failed"]),
        "dispute": (["charge", "amount", "reason", "evidence_due_at"], ["needs_response", "under_review", "won", "lost"]),
        "coupon": (["name", "percent_off_count", "duration", "redemption_count"], ["valid", "expired"]),
    }),
    "crm": ("CRM", "Accounts, contacts, leads, and opportunities.", {
        "account": (["name", "industry", "owner", "employee_count", "annual_revenue_usd"], ["prospect", "customer", "churned"]),
        "contact": (["name", "email", "account", "title", "phone"], ["active", "unsubscribed"]),
        "lead": (["name", "company", "source", "score_count", "owner"], ["new", "working", "qualified", "disqualified"]),
        "opportunity": (["name", "account", "amount", "stage", "close_at", "owner"], ["open", "won", "lost"]),
        "campaign": (["name", "channel", "budget_usd", "lead_count"], ["planned", "running", "completed"]),
        "task": (["subject", "owner", "related_to", "due_at"], ["open", "completed"]),
        "quote": (["opportunity", "amount", "valid_until_at"], ["draft", "sent", "accepted", "rejected"]),
    }),
    "incidents": ("Incidents", "Incidents, alerts, on-call schedules, and postmortems.", {
        "incident": (["title", "service", "severity", "commander", "responder_count"], ["triggered", "acknowledged", "resolved"]),
        "alert": (["summary", "service", "source", "incident"], ["firing", "acknowledged", "resolved"]),
        "oncall_schedule": (["name", "team", "current_oncall", "rotation"], ["active", "paused"]),
        "escalation_policy": (["name", "team", "level_count"], ["active", "disabled"]),
        "postmortem": (["incident", "author", "summary", "action_item_count"], ["draft", "in_review", "published"]),
        "maintenance_window": (["service", "starts_at", "ends_at", "description"], ["scheduled", "in_progress", "completed"]),
    }),
    "deployments": ("Deployments", "Deployments, environments, builds, and feature flags.", {
        "deployment": (["service", "environment", "version", "deployed_by", "duration_seconds_count"], ["succeeded", "failed", "rolled_back", "in_progress"]),
        "environment": (["name", "region", "cluster", "is_production"], ["healthy", "degraded"]),
        "build": (["service", "commit", "branch", "duration_seconds_count"], ["passed", "failed", "running"]),
        "artifact": (["name", "build", "size_mb_count", "digest"], ["available", "expired"]),
        "feature_flag": (["key", "service", "rollout_percent_count", "owner"], ["on", "off", "partial"]),
        "rollback": (["deployment", "reason", "initiated_by"], ["completed", "failed"]),
    }),
    "cloud-compute": ("Cloud compute", "Virtual machines, disks, images, and snapshots.", {
        "instance": (["name", "zone", "machine_type", "image", "cpu_count", "memory_gb_count"], ["running", "stopped", "terminated"]),
        "disk": (["name", "zone", "size_gb_count", "type", "attached_to"], ["ready", "attached", "deleting"]),
        "image": (["name", "family", "os", "size_gb_count"], ["ready", "deprecated"]),
        "snapshot": (["name", "source_disk", "size_gb_count"], ["ready", "creating"]),
        "instance_group": (["name", "zone", "size", "template"], ["stable", "scaling"]),
        "reservation": (["name", "zone", "machine_type", "instance_count"], ["active", "expired"]),
    }),
    "object-storage": ("Object storage", "Buckets, objects, and lifecycle rules.", {
        "bucket": (["name", "region", "storage_class", "object_count", "is_public"], ["active", "locked"]),
        "object": (["key", "bucket", "size", "content_type", "etag"], ["stored", "archived"]),
        "lifecycle_rule": (["bucket", "prefix", "days_count", "action"], ["enabled", "disabled"]),
        "access_policy": (["bucket", "principal", "permission"], ["active", "revoked"]),
        "replication_job": (["source_bucket", "destination_bucket", "object_count"], ["running", "completed", "failed"]),
        "signed_url": (["bucket", "key", "expires_at"], ["valid", "expired"]),
    }),
    "databases": ("Databases", "Managed database clusters, backups, and users.", {
        "cluster": (["name", "engine", "version", "region", "node_count"], ["available", "maintenance", "stopped"]),
        "database": (["name", "cluster", "owner", "size_gb_count"], ["online", "offline"]),
        "backup": (["cluster", "size_gb_count", "retention_days_count"], ["completed", "running", "failed"]),
        "db_user": (["name", "cluster", "role"], ["active", "locked"]),
        "slow_query": (["cluster", "query", "duration_ms_count", "database"], ["new", "acknowledged"]),
        "read_replica": (["name", "cluster", "region", "lag_ms_count"], ["available", "lagging"]),
    }),
    "dns": ("DNS", "Zones, records, and health checks.", {
        "zone": (["name", "record_count", "is_private"], ["active", "pending"]),
        "record": (["zone", "name", "type", "value", "ttl_count"], ["active", "disabled"]),
        "health_check": (["name", "target", "interval_count"], ["healthy", "unhealthy"]),
        "certificate": (["domain", "issuer", "expires_at"], ["issued", "pending", "expired"]),
        "redirect_rule": (["zone", "source", "destination"], ["enabled", "disabled"]),
    }),
    "monitoring": ("Monitoring", "Dashboards, monitors, metrics, and SLOs.", {
        "monitor": (["name", "query", "threshold", "owner"], ["ok", "warn", "alert", "no_data"]),
        "dashboard": (["title", "owner", "widget_count"], ["shared", "private"]),
        "metric": (["name", "unit", "type", "host_count"], ["active", "inactive"]),
        "slo": (["name", "service", "target_percent", "error_budget_remaining"], ["met", "at_risk", "breached"]),
        "synthetic_test": (["name", "url", "location_count", "frequency_seconds_count"], ["passing", "failing", "paused"]),
        "notebook": (["title", "author", "cell_count"], ["draft", "published"]),
    }),
    "logging": ("Logging", "Log indexes, saved searches, and pipelines.", {
        "index": (["name", "retention_days_count", "daily_gb_count"], ["active", "paused"]),
        "saved_search": (["name", "query", "owner"], ["shared", "private"]),
        "pipeline": (["name", "filter", "processor_count"], ["enabled", "disabled"]),
        "archive": (["name", "destination", "size_gb_count"], ["active", "rehydrating"]),
        "log_alert": (["name", "query", "threshold", "notify"], ["ok", "triggered"]),
    }),
    "identity": ("Identity", "Users, groups, roles, and sign-in policies.", {
        "user": (["name", "email", "department", "manager", "mfa_enabled"], ["active", "suspended", "deprovisioned"]),
        "group": (["name", "description", "member_count"], ["active", "archived"]),
        "role": (["name", "description", "permission_count"], ["active", "deprecated"]),
        "app_assignment": (["user", "application", "role"], ["assigned", "revoked"]),
        "signin_policy": (["name", "priority", "rule_count"], ["active", "inactive"]),
        "api_token": (["name", "owner", "expires_at"], ["active", "revoked"]),
        "audit_event": (["actor", "action", "target", "ip_address"], ["success", "failure"]),
    }),
    "secrets": ("Secrets", "Vaults, secrets, keys, and rotation policies.", {
        "vault": (["name", "region", "secret_count"], ["active", "sealed"]),
        "secret": (["name", "vault", "version_count", "rotated_at"], ["active", "disabled", "pending_deletion"]),
        "encryption_key": (["name", "algorithm", "vault"], ["enabled", "disabled"]),
        "rotation_policy": (["secret", "interval_days_count"], ["enabled", "disabled"]),
        "access_grant": (["secret", "principal", "permission"], ["granted", "revoked"]),
    }),
    "email": ("Email", "Mailboxes, messages, drafts, and filters.", {
        "mailbox": (["address", "owner", "message_count", "quota_mb_count"], ["active", "suspended"]),
        "message": (["mailbox", "sender", "subject", "folder", "is_read"], ["received", "sent", "trashed"]),
        "draft": (["mailbox", "to", "subject", "body"], ["draft", "scheduled"]),
        "filter": (["mailbox", "criteria", "action"], ["enabled", "disabled"]),
        "label": (["mailbox", "name", "message_count"], ["visible", "hidden"]),
        "auto_reply": (["mailbox", "message", "ends_at"], ["on", "off"]),
    }),
    "calendar": ("Calendar", "Calendars, events, rooms, and availability.", {
        "calendar": (["name", "owner", "timezone"], ["active", "hidden"]),
        "event": (["title", "calendar", "organizer", "starts_at", "ends_at", "attendee_count"], ["confirmed", "tentative", "cancelled"]),
        "room": (["name", "building", "capacity_count", "floor"], ["available", "out_of_service"]),
        "attendee": (["event", "email", "response"], ["accepted", "declined", "pending"]),
        "booking_page": (["name", "owner", "duration_minutes_count"], ["published", "unpublished"]),
    }),
    "documents": ("Documents", "Documents, folders, comments, and sharing.", {
        "document": (["title", "folder", "owner", "word_count"], ["draft", "published", "archived"]),
        "folder": (["name", "parent", "owner", "item_count"], ["active", "trashed"]),
        "comment": (["document", "author", "body"], ["open", "resolved"]),
        "share": (["document", "principal", "permission"], ["active", "expired"]),
        "template": (["name", "category", "owner"], ["published", "draft"]),
        "revision": (["document", "author", "change_count"], ["current", "superseded"]),
    }),
    "file-sync": ("File sync", "Shared drives, files, and sync clients.", {
        "drive": (["name", "owner", "used_gb_count", "member_count"], ["active", "locked"]),
        "file": (["name", "drive", "path", "size", "owner"], ["synced", "conflict", "deleted"]),
        "shared_link": (["file", "created_by", "expires_at"], ["active", "revoked"]),
        "device": (["name", "owner", "platform", "last_seen_at"], ["online", "offline"]),
        "file_request": (["title", "folder", "owner", "upload_count"], ["open", "closed"]),
    }),
    "wiki": ("Wiki", "Spaces, pages, and page history.", {
        "space": (["name", "key", "owner", "page_count"], ["current", "archived"]),
        "page": (["title", "space", "author", "view_count"], ["current", "draft", "archived"]),
        "attachment": (["page", "filename", "size"], ["current", "deleted"]),
        "page_comment": (["page", "author", "body"], ["open", "resolved"]),
        "page_label": (["page", "name"], ["active", "removed"]),
    }),
    "hr": ("HR", "Employees, time off, reviews, and job openings.", {
        "employee": (["name", "email", "department", "manager", "title", "location"], ["active", "on_leave", "terminated"]),
        "time_off_request": (["employee", "type", "starts_at", "ends_at", "days_count"], ["pending", "approved", "denied"]),
        "performance_review": (["employee", "reviewer", "cycle", "rating"], ["not_started", "in_progress", "submitted"]),
        "job_opening": (["title", "department", "hiring_manager", "applicant_count"], ["open", "on_hold", "filled"]),
        "candidate": (["name", "email", "job_opening", "stage"], ["active", "hired", "rejected"]),
        "department": (["name", "head", "employee_count"], ["active", "dissolved"]),
        "benefit_enrollment": (["employee", "plan", "coverage"], ["enrolled", "waived"]),
    }),
    "payroll": ("Payroll", "Pay runs, payslips, and tax filings.", {
        "pay_run": (["period", "employee_count", "total_usd", "pay_at"], ["draft", "approved", "paid"]),
        "payslip": (["employee", "pay_run", "gross_usd", "net_usd"], ["issued", "voided"]),
        "tax_filing": (["jurisdiction", "period", "amount"], ["due", "filed", "late"]),
        "deduction": (["employee", "type", "amount"], ["active", "ended"]),
        "contractor_payment": (["contractor", "amount", "invoice_ref"], ["pending", "paid"]),
    }),
    "accounting": ("Accounting", "Ledger accounts, journal entries, and bills.", {
        "ledger_account": (["name", "code", "type", "balance_usd"], ["active", "inactive"]),
        "journal_entry": (["memo", "total", "posted_at", "line_count"], ["draft", "posted", "reversed"]),
        "bill": (["vendor", "amount", "due_at"], ["open", "paid", "overdue"]),
        "vendor": (["name", "email", "payment_terms"], ["active", "inactive"]),
        "expense_report": (["employee", "total", "submitted_at", "receipt_count"], ["submitted", "approved", "reimbursed", "rejected"]),
        "budget": (["name", "department", "amount", "spent_usd"], ["on_track", "over_budget"]),
    }),
    "ecommerce": ("E-commerce", "Products, orders, carts, and inventory.", {
        "product": (["name", "sku", "price_usd", "category", "stock_count"], ["active", "draft", "archived"]),
        "order": (["customer", "total", "item_count", "shipping_method"], ["pending", "paid", "shipped", "delivered", "cancelled"]),
        "cart": (["customer", "item_count", "total"], ["active", "abandoned", "converted"]),
        "inventory_level": (["product", "warehouse", "available_count"], ["in_stock", "low", "out_of_stock"]),
        "discount": (["code", "percent_off_count", "usage_count"], ["active", "expired"]),
        "product_review": (["product", "author", "rating", "body"], ["published", "pending", "rejected"]),
        "collection": (["title", "product_count", "sort_order"], ["published", "hidden"]),
    }),
    "shipping": ("Shipping", "Shipments, labels, carriers, and returns.", {
        "shipment": (["order", "carrier", "tracking_number", "weight_kg_count"], ["label_created", "in_transit", "delivered", "exception"]),
        "label": (["shipment", "format", "cost_usd"], ["valid", "voided"]),
        "carrier_account": (["carrier", "account_number", "region"], ["connected", "disconnected"]),
        "return_request": (["order", "reason", "item_count"], ["requested", "approved", "received", "refunded"]),
        "pickup": (["carrier", "address", "scheduled_at"], ["scheduled", "completed", "cancelled"]),
    }),
    "warehouse": ("Warehouse", "Warehouses, bins, stock movements, and purchase orders.", {
        "warehouse": (["name", "city", "capacity_count"], ["operational", "closed"]),
        "bin": (["code", "warehouse", "sku", "quantity_count"], ["occupied", "empty"]),
        "stock_movement": (["sku", "from_bin", "to_bin", "quantity_count"], ["planned", "completed"]),
        "purchase_order": (["supplier", "total", "line_count", "expected_at"], ["draft", "sent", "received", "closed"]),
        "supplier": (["name", "country", "lead_time_days_count"], ["approved", "suspended"]),
        "cycle_count": (["warehouse", "counted_by", "variance_count"], ["scheduled", "completed"]),
    }),
    "support-desk": ("Support desk", "Support conversations, macros, and satisfaction ratings.", {
        "conversation": (["subject", "customer", "assignee", "channel", "priority"], ["new", "open", "pending", "solved"]),
        "macro": (["title", "body", "usage_count"], ["active", "inactive"]),
        "satisfaction_rating": (["conversation", "score", "comment"], ["offered", "received"]),
        "help_article": (["title", "section", "author", "view_count"], ["published", "draft"]),
        "agent": (["name", "email", "team", "open_conversation_count"], ["online", "away", "offline"]),
        "sla_policy": (["name", "first_response_minutes_count", "resolution_hours_count"], ["active", "inactive"]),
    }),
    "marketing": ("Marketing", "Email campaigns, audiences, and forms.", {
        "campaign": (["name", "audience", "subject", "sent_count", "open_rate"], ["draft", "scheduled", "sent"]),
        "audience": (["name", "member_count", "source"], ["active", "archived"]),
        "form": (["name", "page", "submission_count"], ["live", "paused"]),
        "landing_page": (["title", "url", "visit_count"], ["published", "draft"]),
        "automation": (["name", "trigger", "step_count"], ["running", "paused"]),
        "subscriber": (["email", "audience", "source"], ["subscribed", "unsubscribed", "bounced"]),
    }),
    "analytics": ("Analytics", "Events, funnels, cohorts, and reports.", {
        "event_definition": (["name", "description", "volume_count"], ["active", "hidden"]),
        "funnel": (["name", "step_count", "conversion_rate"], ["saved", "draft"]),
        "cohort": (["name", "user_count", "definition"], ["static", "dynamic"]),
        "report": (["name", "owner", "chart_type"], ["shared", "private"]),
        "experiment": (["name", "variant_count", "metric", "owner"], ["running", "concluded", "draft"]),
        "data_export": (["name", "destination", "row_count"], ["queued", "completed", "failed"]),
    }),
    "data-warehouse": ("Data warehouse", "Datasets, tables, queries, and scheduled jobs.", {
        "dataset": (["name", "project", "location", "table_count"], ["active", "deleted"]),
        "table": (["name", "dataset", "row_count", "size_gb_count"], ["active", "expired"]),
        "query_job": (["sql", "user", "bytes_processed_count", "duration_ms_count"], ["done", "running", "failed"]),
        "scheduled_query": (["name", "schedule", "destination_table"], ["enabled", "disabled"]),
        "view": (["name", "dataset", "definition"], ["active", "broken"]),
        "reservation_slot": (["name", "slot_count", "edition"], ["active", "pending"]),
    }),
    "etl": ("ETL", "Connectors, syncs, and transformations.", {
        "connector": (["name", "source_type", "destination", "table_count"], ["active", "paused", "broken"]),
        "sync": (["connector", "row_count", "duration_seconds_count"], ["succeeded", "failed", "running"]),
        "transformation": (["name", "model", "schedule"], ["enabled", "disabled"]),
        "schema_change": (["connector", "table", "change_type"], ["detected", "applied", "ignored"]),
        "destination": (["name", "type", "region"], ["connected", "disconnected"]),
    }),
    "ml-platform": ("ML platform", "Models, training jobs, endpoints, and datasets.", {
        "model": (["name", "framework", "version", "owner"], ["registered", "staging", "production", "archived"]),
        "training_job": (["model", "dataset", "gpu_count", "duration_minutes_count"], ["queued", "running", "succeeded", "failed"]),
        "endpoint": (["name", "model", "instance_count", "latency_ms_count"], ["serving", "updating", "failed"]),
        "feature_set": (["name", "entity", "feature_count"], ["online", "offline"]),
        "evaluation": (["model", "dataset", "metric", "score"], ["completed", "running"]),
        "labeling_job": (["dataset", "labeler_count", "item_count"], ["in_progress", "completed"]),
    }),
    "containers": ("Containers", "Clusters, workloads, pods, and services.", {
        "cluster": (["name", "region", "version", "node_count"], ["running", "upgrading", "degraded"]),
        "workload": (["name", "namespace", "cluster", "replica_count", "image"], ["available", "progressing", "failed"]),
        "pod": (["name", "namespace", "node", "restart_count"], ["running", "pending", "crash_loop", "succeeded"]),
        "service": (["name", "namespace", "type", "port_count"], ["active", "deleted"]),
        "namespace": (["name", "cluster", "workload_count"], ["active", "terminating"]),
        "config_map": (["name", "namespace", "key_count"], ["active", "deleted"]),
        "node_pool": (["name", "cluster", "machine_type", "node_count"], ["running", "scaling"]),
    }),
    "container-registry": ("Container registry", "Repositories, images, and vulnerability scans.", {
        "repository": (["name", "visibility", "image_count"], ["active", "archived"]),
        "image": (["repository", "tag", "digest", "size_mb_count"], ["active", "untagged"]),
        "vulnerability_scan": (["image", "critical_count", "high_count"], ["completed", "running", "failed"]),
        "retention_policy": (["repository", "keep_count"], ["enabled", "disabled"]),
        "pull_token": (["name", "repository", "expires_at"], ["active", "revoked"]),
    }),
    "cdn": ("CDN", "Distributions, cache rules, and purges.", {
        "distribution": (["domain", "origin", "price_class", "request_count"], ["deployed", "in_progress", "disabled"]),
        "cache_rule": (["distribution", "path_pattern", "ttl_count"], ["active", "inactive"]),
        "purge": (["distribution", "path", "requested_by"], ["pending", "completed"]),
        "waf_rule": (["name", "action", "match_count"], ["enabled", "disabled"]),
        "edge_function": (["name", "distribution", "runtime"], ["deployed", "draft"]),
    }),
    "feature-flags": ("Feature flags", "Flags, segments, and experiments.", {
        "flag": (["key", "project", "owner", "variation_count"], ["on", "off"]),
        "segment": (["name", "project", "rule_count", "user_count"], ["active", "archived"]),
        "environment": (["name", "project", "flag_count"], ["active", "archived"]),
        "flag_change": (["flag", "author", "comment"], ["applied", "scheduled"]),
        "approval_request": (["flag", "requester", "reviewer"], ["pending", "approved", "declined"]),
    }),
    "security-scanning": ("Security scanning", "Findings, scans, and policy exceptions.", {
        "finding": (["title", "asset", "severity", "cve", "owner"], ["open", "triaged", "fixed", "accepted"]),
        "scan": (["target", "scanner", "finding_count"], ["completed", "running", "failed"]),
        "asset": (["name", "type", "owner", "finding_count"], ["monitored", "ignored"]),
        "policy_exception": (["finding", "requested_by", "expires_at"], ["pending", "approved", "expired"]),
        "dependency": (["package", "version", "ecosystem", "vulnerable_count"], ["current", "outdated"]),
    }),
    "endpoint-management": ("Endpoint management", "Devices, compliance policies, and app deployments.", {
        "device": (["name", "owner", "platform", "os_version", "is_encrypted"], ["compliant", "noncompliant", "retired"]),
        "compliance_policy": (["name", "platform", "rule_count"], ["enforced", "audit"]),
        "app_deployment": (["app", "device_group", "installed_count"], ["deploying", "completed", "failed"]),
        "device_group": (["name", "device_count", "criteria"], ["active", "archived"]),
        "remote_action": (["device", "action", "requested_by"], ["pending", "completed", "failed"]),
    }),
    "billing-cloud": ("Cloud billing", "Billing accounts, budgets, and cost reports.", {
        "billing_account": (["name", "currency", "month_to_date_usd"], ["open", "closed"]),
        "cost_budget": (["name", "amount", "spent_usd", "alert_threshold"], ["on_track", "forecast_over", "over"]),
        "cost_report": (["name", "group_by", "period", "total_usd"], ["ready", "generating"]),
        "commitment": (["service", "term", "amount"], ["active", "expired"]),
        "anomaly": (["service", "impact_usd", "detected_at"], ["open", "dismissed"]),
    }),
    "forms": ("Forms", "Forms, responses, and integrations.", {
        "form": (["title", "owner", "question_count", "response_count"], ["accepting", "closed"]),
        "response": (["form", "respondent", "submitted_at"], ["complete", "partial"]),
        "question": (["form", "text", "type"], ["required", "optional"]),
        "form_webhook": (["form", "url", "event"], ["enabled", "disabled"]),
        "theme": (["name", "font", "is_default"], ["active", "archived"]),
    }),
    "e-signature": ("E-signature", "Envelopes, templates, and signers.", {
        "envelope": (["subject", "sender", "signer_count", "sent_at"], ["draft", "sent", "completed", "declined", "voided"]),
        "template": (["name", "owner", "field_count"], ["active", "archived"]),
        "signer": (["envelope", "email", "routing_order"], ["pending", "signed", "declined"]),
        "bulk_send": (["template", "recipient_count"], ["queued", "sending", "done"]),
        "signing_group": (["name", "member_count"], ["active", "inactive"]),
    }),
    "video-meetings": ("Video meetings", "Meetings, recordings, and webinars.", {
        "meeting": (["topic", "host", "starts_at", "participant_count"], ["scheduled", "started", "ended"]),
        "recording": (["meeting", "duration_minutes_count", "size_mb_count"], ["available", "processing", "deleted"]),
        "webinar": (["topic", "host", "registrant_count", "starts_at"], ["scheduled", "live", "ended"]),
        "registrant": (["webinar", "email", "name"], ["approved", "pending", "denied"]),
        "transcript": (["meeting", "language", "word_count"], ["ready", "processing"]),
        "breakout_room": (["meeting", "name", "participant_count"], ["open", "closed"]),
    }),
    "telephony": ("Telephony", "Phone numbers, calls, messages, and queues.", {
        "phone_number": (["number", "country", "assigned_to"], ["active", "released"]),
        "call": (["from_number", "to_number", "duration_seconds_count", "direction"], ["completed", "missed", "voicemail", "in_progress"]),
        "sms_message": (["from_number", "to_number", "body"], ["queued", "delivered", "failed"]),
        "call_queue": (["name", "agent_count", "waiting_count"], ["open", "closed"]),
        "voicemail": (["phone_number", "caller", "duration_seconds_count"], ["new", "listened"]),
        "ivr_flow": (["name", "phone_number", "step_count"], ["published", "draft"]),
    }),
    "maps": ("Maps", "Places, routes, geofences, and fleets.", {
        "place": (["name", "address", "category", "rating"], ["open", "closed"]),
        "route": (["origin", "destination", "distance_km_count", "duration_minutes_count"], ["computed", "stale"]),
        "geofence": (["name", "radius_m_count", "vehicle_count"], ["active", "inactive"]),
        "vehicle": (["plate", "driver", "fleet", "odometer_km_count"], ["moving", "idle", "offline"]),
        "geocode_job": (["address_count", "matched_count"], ["queued", "completed"]),
    }),
    "translation": ("Translation", "Projects, glossaries, and translation jobs.", {
        "translation_project": (["name", "source_language", "target_language_count", "string_count"], ["active", "archived"]),
        "translation_job": (["project", "target_language", "word_count", "translator"], ["queued", "in_progress", "review", "done"]),
        "glossary": (["name", "term_count", "language_pair"], ["active", "draft"]),
        "string": (["project", "key", "source_text"], ["translated", "untranslated", "needs_review"]),
        "translation_memory": (["name", "segment_count"], ["active", "locked"]),
    }),
    "learning": ("Learning", "Courses, enrollments, and certifications.", {
        "course": (["title", "author", "lesson_count", "enrollment_count"], ["published", "draft", "retired"]),
        "enrollment": (["course", "learner", "progress_percent_count"], ["enrolled", "completed", "dropped"]),
        "certification": (["name", "learner", "expires_at"], ["active", "expired"]),
        "learning_path": (["name", "course_count", "owner"], ["published", "draft"]),
        "quiz_attempt": (["course", "learner", "score"], ["passed", "failed"]),
    }),
    "legal": ("Legal", "Contracts, matters, and clause libraries.", {
        "contract": (["title", "counterparty", "owner", "value_usd", "renews_at"], ["draft", "negotiating", "signed", "expired"]),
        "matter": (["name", "type", "lead_counsel", "document_count"], ["open", "closed"]),
        "clause": (["name", "category", "version"], ["approved", "deprecated"]),
        "legal_hold": (["matter", "custodian_count", "issued_at"], ["active", "released"]),
        "obligation": (["contract", "description", "due_at", "owner"], ["upcoming", "met", "missed"]),
    }),
    "procurement": ("Procurement", "Requisitions, vendors, and approvals.", {
        "requisition": (["title", "requester", "amount", "department"], ["draft", "submitted", "approved", "rejected"]),
        "vendor_profile": (["name", "category", "risk_rating", "contract_count"], ["approved", "pending_review", "blocked"]),
        "approval": (["requisition", "approver", "step"], ["pending", "approved", "rejected"]),
        "catalog_item": (["name", "vendor", "price_usd", "unit"], ["available", "discontinued"]),
        "rfp": (["title", "owner", "response_count", "due_at"], ["open", "evaluating", "awarded"]),
    }),
    "facilities": ("Facilities", "Buildings, desks, work orders, and visitors.", {
        "building": (["name", "city", "floor_count", "desk_count"], ["open", "closed"]),
        "desk_booking": (["desk", "employee", "date_at"], ["booked", "checked_in", "cancelled"]),
        "work_order": (["title", "building", "requester", "priority"], ["open", "assigned", "completed"]),
        "visitor": (["name", "host", "building", "arrives_at"], ["expected", "checked_in", "checked_out"]),
        "parking_spot": (["code", "building", "assigned_to", "is_ev"], ["available", "reserved"]),
    }),
    "iot": ("IoT", "Devices, telemetry, firmware, and rules.", {
        "iot_device": (["name", "model", "site", "firmware_version"], ["online", "offline", "updating"]),
        "telemetry_stream": (["device", "metric", "sample_rate_hz_count"], ["active", "paused"]),
        "firmware": (["version", "model", "size_kb_count"], ["released", "beta", "revoked"]),
        "iot_rule": (["name", "condition", "action"], ["enabled", "disabled"]),
        "site": (["name", "region", "device_count"], ["active", "decommissioned"]),
    }),
    "social-media": ("Social media", "Accounts, scheduled posts, and mentions.", {
        "social_account": (["handle", "network", "follower_count"], ["connected", "expired"]),
        "post": (["account", "text", "scheduled_at", "like_count"], ["draft", "scheduled", "published", "failed"]),
        "mention": (["account", "author", "text", "sentiment"], ["new", "replied", "ignored"]),
        "media_asset": (["name", "type", "size_mb_count"], ["ready", "processing"]),
        "content_calendar": (["name", "owner", "post_count"], ["active", "archived"]),
    }),
    "surveys": ("Surveys", "Surveys, panels, and NPS scores.", {
        "survey": (["title", "owner", "question_count", "response_count"], ["draft", "open", "closed"]),
        "survey_response": (["survey", "respondent", "completion_seconds_count"], ["complete", "partial"]),
        "panel": (["name", "member_count", "country"], ["active", "archived"]),
        "nps_score": (["period", "score", "promoter_count", "detractor_count"], ["final", "preliminary"]),
        "distribution": (["survey", "channel", "sent_count"], ["sent", "scheduled"]),
    }),
    "status-page": ("Status page", "Components, incidents, and subscribers for public status pages.", {
        "component": (["name", "group", "description"], ["operational", "degraded", "partial_outage", "major_outage"]),
        "status_incident": (["title", "impact", "component", "update_count"], ["investigating", "identified", "monitoring", "resolved"]),
        "status_subscriber": (["email", "component_count"], ["confirmed", "unconfirmed"]),
        "scheduled_maintenance": (["title", "component", "starts_at"], ["scheduled", "in_progress", "completed"]),
        "uptime_report": (["component", "period", "uptime_percent"], ["final", "preliminary"]),
    }),
}

# Extra records with known values. The benchmark tasks ask about these.
SEEDED: dict[str, dict[str, list[dict]]] = {
    "payments": {
        "customer": [
            {"id": "cus_0420", "name": "Northwind Traders", "email": "billing@northwind.example", "country": "DE", "balance_usd": 12850.0, "status": "delinquent"},
        ],
        "invoice": [
            {"id": "inv_9001", "customer": "cus_0420", "amount": 1200.0, "currency": "usd", "due_at": "2026-11-02T00:00:00Z", "line_item_count": 3, "status": "open"},
            {"id": "inv_9002", "customer": "cus_0420", "amount": 4820.0, "currency": "usd", "due_at": "2026-11-18T00:00:00Z", "line_item_count": 9, "status": "open"},
            {"id": "inv_9003", "customer": "cus_0420", "amount": 6830.0, "currency": "usd", "due_at": "2026-10-01T00:00:00Z", "line_item_count": 4, "status": "paid"},
        ],
    },
    "incidents": {
        "incident": [
            {"id": "inc_1042", "title": "Checkout latency above 2s in eu-west", "service": "checkout", "severity": "SEV-2", "commander": "Priya Raman", "responder_count": 4, "status": "acknowledged"},
        ],
        "oncall_schedule": [
            {"id": "sch_0077", "name": "Checkout primary", "team": "checkout", "current_oncall": "Mateo Alvarez", "rotation": "weekly", "status": "active"},
        ],
    },
    "deployments": {
        "deployment": [
            {"id": f"dep_77{n}", "service": "checkout", "environment": "production", "version": f"v4.12.{n}", "deployed_by": "ci-bot", "duration_seconds_count": 300 + n, "status": status}
            for n, status in enumerate(["failed", "succeeded", "failed", "rolled_back", "failed", "succeeded"])
        ],
    },
    "team-chat": {
        "channel": [
            {"id": "chn_0310", "name": "checkout-oncall", "topic": "Checkout on-call and incident coordination", "owner": "Priya Raman", "member_count": 18, "is_private": False, "status": "active"},
        ],
    },
}

VERBS = ("list", "get", "search", "create", "update", "delete")


def plural(word: str) -> str:
    if word.endswith("y") and word[-2:-1] not in "aeiou":
        return word[:-1] + "ies"
    if word.endswith(("s", "x", "ch", "sh")):
        return word + "es"
    return word + "s"


def tool_count(services: dict = SERVICES) -> int:
    return sum(len(entities) * len(VERBS) + 1 for _, _, entities in services.values())
