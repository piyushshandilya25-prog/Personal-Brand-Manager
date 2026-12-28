import os
import tempfile

# Must be set before `app` is imported anywhere.
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["LLM_API_KEY"] = "test-key"
os.environ["DISABLE_SCHEDULER"] = "1"
