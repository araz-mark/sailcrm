
import json
import logging
import redis.asyncio as redis
from backend.libs.common.config import get_config

logger = logging.getLogger(__name__)

async def publish_event(channel: str, message: dict) -> None:
    """
    Publish an event to a Redis channel.
    
    Args:
        channel: The Redis channel name.
        message: The message dictionary/object to publish.
    """
    config = get_config()
    redis_url = config.redis.redis_url
    
    try:
        # Prepare connection arguments
        redis_kwargs = {
            "encoding": "utf-8", 
            "decode_responses": True,
        }
        
        # Only pass SSL options if SSL is enabled
        if config.redis.ssl:
            redis_kwargs["ssl_cert_reqs"] = config.redis.ssl_cert_reqs
            
        client = redis.from_url(
            redis_url, 
            **redis_kwargs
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
