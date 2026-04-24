# Title: Package entry point
# Version: 0.1.0
# Note: Starts the command-line scheduler entry point for the local restock monitoring service.

from .scheduler import main


if __name__ == "__main__":
    main()
