#!/usr/bin/env bash
# 面板启停：start / stop / restart / status
BASE=/vol2/monitors
PIDFILE=$BASE/panel.pid
LOG=$BASE/logs/panel.log
case "$1" in
  start)
    if [ -f $PIDFILE ] && kill -0 $(cat $PIDFILE) 2>/dev/null; then echo "已在运行 PID=$(cat $PIDFILE)"; exit 0; fi
    nohup $BASE/venv/bin/python $BASE/bin/panel.py >> $LOG 2>&1 &
    echo $! > $PIDFILE
    sleep 2
    echo "面板已启动 PID=$(cat $PIDFILE)"
    ;;
  stop)
    [ -f $PIDFILE ] && kill $(cat $PIDFILE) 2>/dev/null && echo "已停止" || echo "未在运行"
    rm -f $PIDFILE
    ;;
  restart) $0 stop; $0 start ;;
  status)
    if [ -f $PIDFILE ] && kill -0 $(cat $PIDFILE) 2>/dev/null; then echo "运行中 PID=$(cat $PIDFILE)"; else echo "未运行"; fi
    ;;
  *) echo "用法: panel_ctl.sh start|stop|restart|status" ;;
esac
