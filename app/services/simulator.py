"""
动机式访谈模拟器模块

注意：此文件是为了向后兼容而保留的，实际实现已移至 app/services/simulator/ 目录下的各个模块
"""

from .simulator.core import MISimulator

__all__ = ["MISimulator"]
