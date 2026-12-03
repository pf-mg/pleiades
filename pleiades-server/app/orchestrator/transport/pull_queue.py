class PullQueueTransport:
    """Future v1 WAN/NAT transport.

    This strategy will invert the flow so Workers pull jobs from the central
    server, avoiding inbound workstation connectivity requirements. It is a
    documented stub in v0.1.
    """

    async def dispatch(self, *args, **kwargs):
        raise NotImplementedError("PullQueueTransport is planned for v1.")

    async def health(self, *args, **kwargs):
        raise NotImplementedError("PullQueueTransport is planned for v1.")
