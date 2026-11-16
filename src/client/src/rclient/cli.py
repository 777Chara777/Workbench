import argparse
import sys


def main():
    parser = argparse.ArgumentParser(description="Minecraft Recipe Editor - Client CLI")
    parser.add_argument("--gui", action="store_true", help="Запустить GUI режим")
    args = parser.parse_args()

    if args.gui:
        print("Запуск GUI...")
        # Здесь будет инициализация DearPyGui
    else:
        print("Клиентский CLI запущен. Используйте --gui для запуска интерфейса.")


if __name__ == "__main__":
    sys.exit(main())
