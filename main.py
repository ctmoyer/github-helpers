from github_helpers.app_auth import GitHubAppAuthenticator
from dotenv import load_dotenv
import os
load_dotenv()

if __name__ == "__main__":
    auth = GitHubAppAuthenticator()
    
