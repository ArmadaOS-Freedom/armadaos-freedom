import asyncio

import mobile_state


class Plugin:
    async def get_mobile_status(self):
        return await asyncio.to_thread(mobile_state.get_status)

    async def set_dial(self, connected, apn, sim_slot=None):
        await asyncio.to_thread(mobile_state.set_dial, connected, apn, sim_slot=sim_slot)
        return await self.get_mobile_status()

    async def set_network_priority(self, preferred):
        await asyncio.to_thread(mobile_state.set_priority, preferred)
        return await self.get_mobile_status()
