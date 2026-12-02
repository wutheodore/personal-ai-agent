def factorial(n):
    if n < 0:
        raise ValueError("Factorial of a negative number is not defined.")
    if n == 0:
        return 1
    else:
        return n * factorial(n - 1)

# Example usage
print(factorial(5))  # Output: 120
