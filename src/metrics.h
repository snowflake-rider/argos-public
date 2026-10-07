#pragma once
#include <QByteArray>
#include <QMutex>
#include <QString>
#include <QThread>
#include <QWaitCondition>
#include <atomic>
#include <deque>

// Benchmark output never performs file I/O on the GUI thread. A slow/full disk
// fails the benchmark explicitly instead of building an unbounded write queue.
class MetricsWriter final : public QThread {
  public:
    explicit MetricsWriter(QString path) : path_(std::move(path)) {}
    ~MetricsWriter() override { finish(); }
    bool append(QByteArray row);
    void finish();
    bool failed() const { return failed_.load(); }

  protected:
    void run() override;

  private:
    QString path_;
    QMutex mutex_;
    QWaitCondition ready_;
    std::deque<QByteArray> queue_;
    bool stopping_ = false;
    std::atomic_bool failed_{false};
};
