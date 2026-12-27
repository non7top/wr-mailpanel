import uvicorn

uvicorn.run("relayd.controld.app:from_environment", factory=True, host="0.0.0.0", port=8000)
