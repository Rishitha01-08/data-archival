# Online-tier estimates for other cloud providers

The AWS S3 adapter uses the checked-in US East (N. Virginia) snapshot. For
other providers, an uploaded JSON profile defines the prices and same-provider
transition paths for **one exact region and account configuration**. No rate is
copied from AWS or inferred from the provider name.

## Run an analysis in the website

1. Start with the [version 1 CSV templates](external-data-import.md). Use the
   provider, region, and tier names that match your JSON profile exactly in
   `storage-policy.csv`. Suggested provider IDs are `google-gcs`,
   `azure-blob`, and `ibm-cos`. Other provider IDs work the same way.
2. Copy the [synthetic profile example](../templates/external/online-profiles-v1.example.json).
   Replace the provider, region, tier names, rates, billing units and allowed
   transitions with values for your actual provider and configuration.
3. Supply a dated source URL. Rates are USD per GB or GiB-month, per read
   request, per retrieved GB or GiB, and per transitioned object. Convert
   published request prices to **per request** before entering them. An
   explicit zero means there is no charge for that specific component.
4. For a tier that charges for retrieval, supply retrieved bytes for the
   selected window using the restore-workload CSV. Use zero for
   `restore_requests` and `restored_copy_byte_days` for online access.
5. Sign in, open **New analysis**, and upload your CSVs and the JSON under
   **Online-tier pricing profile**. For CLI use, pass the JSON to
   `recommend_external.py --online-profiles` along with the normal inputs.

A profile file can contain multiple provider and region entries. The engine
keeps holds, checks the minimum storage commitment, checks declared
transitions, and compares storage, requests, retrieved bytes, and one
transition charge. Access is modeled as online, with no archive restore wait.
Review the provider's latency and SLA if you have strict access requirements.

| Provider | Scope to enter and verify |
| --- | --- |
| Google Cloud Storage | Location and the direct-access classes you want to compare. [Pricing](https://cloud.google.com/storage/pricing) |
| Azure Blob Storage | Region, account type and redundancy, and online Hot, Cool or Cold tiers. [Access tiers and billing](https://learn.microsoft.com/azure/storage/blobs/access-tiers-overview) |
| IBM Cloud Object Storage | Region or location, service plan, online classes, and whether the declared change is available for those buckets. [Storage classes](https://cloud.ibm.com/docs/cloud-object-storage/basics?topic=cloud-object-storage-classes) |
| Other providers | Use the same profile contract and verify regional rates, transition mechanics and billing units. |

This feature estimates **online-tier costs using uploaded rates**. It does not
fetch rates, validate account configuration against a provider, price offline
restore or rehydration for non-AWS providers, model fees for cross-cloud
migration, or connect directly to cloud logs. Use only supported online
transitions and include any applicable per-object operation charges in the
profile. Network egress, replication, taxes and account discounts are outside
the comparison. The example prices are synthetic fixtures. Keep an audit copy
of the exact profile used for each run. The research replay remains AWS-only.
