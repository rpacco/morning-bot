"""
Centralized Twitter/X client.

Single source of truth for posting tweets with media.
Previously duplicated across 5 different tweet.py modules.
"""
import io
import logging
import os

import tweepy

logger = logging.getLogger(__name__)


class TwitterClient:
    """
    Thin wrapper around Tweepy that handles authentication and media upload.

    Credentials are read from environment variables at instantiation time so the
    class can be constructed once per Cloud Function invocation and reused.
    """

    def __init__(self) -> None:
        self._api, self._client = self._build_clients()

    def _build_clients(self) -> tuple[tweepy.API, tweepy.Client]:
        consumer_key = os.environ["CONSUMER_KEY"]
        consumer_secret = os.environ["CONSUMER_SECRET"]
        access_token = os.environ["ACCESS_TOKEN"]
        access_secret = os.environ["ACCESS_SECRET"]
        bearer_token = os.environ["BEARER_TOKEN"]

        auth = tweepy.OAuthHandler(consumer_key, consumer_secret)
        auth.set_access_token(access_token, access_secret)
        api = tweepy.API(auth=auth, wait_on_rate_limit=True)

        client = tweepy.Client(
            consumer_key=consumer_key,
            consumer_secret=consumer_secret,
            access_token=access_token,
            access_token_secret=access_secret,
            bearer_token=bearer_token,
            wait_on_rate_limit=True,
        )
        return api, client

    def post_with_image(
        self, text: str, image_name: str, image_buffer: io.BytesIO
    ) -> None:
        """
        Upload an image to Twitter and create a tweet with the provided text.

        Args:
            text: Tweet body text.
            image_name: File name used only as identifier for the Twitter API upload.
            image_buffer: In-memory BytesIO of the chart image (JPEG/PNG).
        """
        media_id = self._api.media_upload(
            filename=image_name, file=image_buffer
        ).media_id_string
        self._client.create_tweet(text=text, media_ids=[media_id])
        logger.info("Tweet posted successfully for '%s'.", image_name)


# Module-level singleton – reused across calls within the same Function instance.
_client: TwitterClient | None = None


def get_twitter_client() -> TwitterClient:
    """Return the shared TwitterClient instance (lazy singleton)."""
    global _client
    if _client is None:
        _client = TwitterClient()
    return _client


def create_tweet(text: str, image_path: str, image_buffer: io.BytesIO) -> None:
    """
    Backward-compatible helper kept to ease migration.

    Prefer calling `get_twitter_client().post_with_image(...)` directly in new code.
    """
    get_twitter_client().post_with_image(text, image_path, image_buffer)
