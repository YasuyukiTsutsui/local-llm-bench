class WorklogError(Exception):
    def __init__(self, message, code=3):
        super().__init__(message)
        self.code = code
