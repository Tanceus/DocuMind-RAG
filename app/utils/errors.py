class DocuMindError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class LimitError(DocuMindError):
    def __init__(self, message: str, retry_after: int):
        super().__init__(message, status_code=429)
        self.retry_after = retry_after


class UnavailableError(DocuMindError):
    def __init__(self, message: str, retry_after: int, status_code: int = 503):
        super().__init__(message, status_code=status_code)
        self.retry_after = retry_after


class AuthError(DocuMindError):
    def __init__(self, message: str = "Invalid or expired token"):
        super().__init__(message, status_code=401)
