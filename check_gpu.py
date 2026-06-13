import paddle
import sys

print(f"Python: {sys.version}")
print(f"Paddle version: {paddle.__version__}")
print(f"Paddle commit: {paddle.version.commit}")

try:
    print("Checking CUDA availability...")
    print(f"is_compiled_with_cuda: {paddle.is_compiled_with_cuda()}")
    print(f"get_device: {paddle.get_device()}")
    
    print("Running paddle.utils.run_check()...")
    paddle.utils.run_check()
    print("run_check() passed successfully.")
except Exception as e:
    print(f"Error occurred: {e}")
    import traceback
    traceback.print_exc()
