
import json
import logging
import redis.asyncio as redis
from backend.libs.common.config import get_config
from backend.libs.common.redis_endpoint import connection_kwargs, endpoint_url

logger = logging.getLogger(__name__)

async def publish_event(channel: str, message: dict) -> None:
    """
    Publish an event to a Redis channel.
    
    Args:
        channel: The Redis channel name.
        message: The message dictionary/object to publish.
    """
    config = get_config()
    redis_url = endpoint_url(config.redis)
    
    try:
        client = redis.from_url(
            redis_url, 
            **connection_kwargs(config.redis)
        )
        
        payload = json.dumps(message)
        logger.info(f"Attempting to publish to {channel} using Redis URL: {redis_url}")
        await client.publish(channel, payload)
        logger.info(f"Successfully published event to {channel}: {payload}")
        
    except Exception as e:
        logger.error(f"Failed to publish event to {channel}: {e}")
        # We might want to re-raise depending on criticality, 
        # but for notifications, logging is often sufficient.
    finally:
        if 'client' in locals():
            await client.close()
