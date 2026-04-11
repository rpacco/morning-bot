# Re-export create_tweet from the centralized Twitter client.
# The duplicated implementation was removed in favor of utils.twitter_client.
from utils.twitter_client import create_tweet  # noqa: F401