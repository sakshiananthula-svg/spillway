"""Pick the queue/store implementation from settings['mode']."""


def make_backends(settings):
    if settings["mode"] == "aws":
        from .aws import DynamoStore, SqsQueue

        return SqsQueue(settings), DynamoStore(settings)
    from .local import LocalQueue, LocalStore

    return LocalQueue(settings), LocalStore(settings)
