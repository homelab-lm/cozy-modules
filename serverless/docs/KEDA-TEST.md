# KEDA queue scaling test

Use a uniquely named namespace labelled
cozy-modules.io/test=keda. Create a disposable RabbitMQ Deployment, a worker
Deployment with zero replicas, and a RabbitMQ ScaledObject targeting the
worker. Publish one message to a dedicated queue, then verify these states:

1. The official Package and HelmRelease are Ready.
2. The ScaledObject is Ready and Active.
3. The worker changes from zero to one replica.
4. Removing the message makes the worker return to zero after its cooldown.

The current laboratory DNS suffix does not resolve generic cluster.local
service names. For this isolated test, retrieve the RabbitMQ Service ClusterIP
and use it only in the temporary ScaledObject host URL. Never commit
credentials, service IPs, or test namespace names.

Delete the labelled namespace after capturing the evidence. Verify that the
namespace and its workload resources are gone before reporting cleanup.
