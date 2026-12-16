import unittest

from django.core.cache import cache
from django.test.runner import DiscoverRunner


class CleanCacheTestResult(unittest.TextTestResult):
    def startTest(self, test):
        cache.clear()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        cache.clear()


class CleanCacheTextTestRunner(unittest.TextTestRunner):
    resultclass = CleanCacheTestResult


class CleanCacheTestRunner(DiscoverRunner):
    test_runner = CleanCacheTextTestRunner
